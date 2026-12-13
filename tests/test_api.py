"""审批台 API 测试。"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from secops.platform.api.app import create_app
from secops.platform.auth.passwords import hash_password

PASSWORD = "Passw0rd!"

SSH = {
    "rule": "ssh_bruteforce",
    "host": "web-01",
    "src_ip": "172.19.0.4",
    "severity_hint": "high",
    "frequency": 8,
}

SCAN = {
    "rule": "port_scan_internal",
    "host": "pc-07",
    "src_ip": "10.0.0.8",
    "severity_hint": "low",
}


@pytest.fixture()
def client(tmp_path):
    app = create_app(
        store_path=str(tmp_path / "store.db"),
        checkpoint_path=str(tmp_path / "ckpt.db"),
        sweep_interval=0,
    )
    with TestClient(app) as test_client:
        store = test_client.app.state.ctx.store
        store.create_user("admin", "t1", hash_password(PASSWORD), "admin")
        token = test_client.post(
            "/api/auth/login",
            json={"username": "admin", "password": PASSWORD},
        ).json()["token"]
        test_client.headers.update({"Authorization": f"Bearer {token}"})
        yield test_client


def test_health_and_index(client):
    assert client.get("/health").json()["status"] == "ok"
    page = client.get("/")
    assert page.status_code == 200
    assert "SecOps 审批台" in page.text
    assert "Agent 工作台" in page.text  # 首页已是可视化工作台
    assert client.get("/classic").status_code == 200


def test_dashboard_and_knowledge_search(client):
    """工作台聚合接口与知识库检索（画评分条依赖 score_parts）。"""
    dashboard = client.get("/api/dashboard").json()
    for key in ("cases", "pending", "actions", "findings", "audit", "usage", "recent_runs"):
        assert key in dashboard
    assert dashboard["audit"]["ok"] is True

    hits = client.get("/api/knowledge/search", params={"q": "ssh 暴力破解"}).json()["hits"]
    assert hits
    assert {"doc_id", "title", "score"} <= set(hits[0])


def test_eval_endpoint_runs_retrieval(client):
    """一键评测是真跑：22 条检索 query，返回三路指标。"""
    report = client.post("/api/eval/run", json={"name": "retrieval"}).json()
    assert report["total"] == 22
    assert {"bm25", "vector", "hybrid"} <= set(report["modes"])
    assert 0.0 <= report["modes"]["hybrid"]["hit@1"] <= 1.0


def test_create_low_case_is_closed(client):
    response = client.post("/api/cases", json={"alert": SCAN})
    assert response.status_code == 200
    body = response.json()
    assert body["run_status"] == "completed"
    assert body["case_status"] == "closed"

    cases = client.get("/api/cases").json()["cases"]
    assert len(cases) == 1


def test_approval_flow_executes_action(client):
    created = client.post(
        "/api/cases", json={"case_id": "INC-TEST-1", "alert": SSH}
    ).json()
    assert created["run_status"] == "interrupted"
    assert created["pending_approval"]["action"]["kind"] == "block_ip"

    approvals = client.get("/api/approvals").json()["approvals"]
    assert len(approvals) == 1

    approved = client.post(
        "/api/cases/INC-TEST-1/approve",
        json={"approver": "alice", "note": "确认爆破"},
    ).json()
    assert approved["case_status"] == "contained"

    detail = client.get("/api/cases/INC-TEST-1").json()
    assert detail["case"]["status"] == "contained"
    assert detail["snapshot"]["action_result"]["executed"] is True

    audit = client.get("/api/audit/verify").json()
    assert audit["ok"] is True
    assert [e["event_type"] for e in audit["events"]] == [
        "action_executed",
        "case_closed",
    ]


def test_reject_does_not_execute(client):
    client.post("/api/cases", json={"case_id": "INC-TEST-2", "alert": SSH})

    rejected = client.post(
        "/api/cases/INC-TEST-2/reject",
        json={"approver": "bob", "note": "误报"},
    ).json()
    assert rejected["case_status"] == "rejected"

    audit = client.get("/api/audit/verify").json()
    assert all(e["event_type"] != "action_executed" for e in audit["events"])


def test_timeout_sweep(client):
    client.post("/api/cases", json={"case_id": "INC-TEST-3", "alert": SSH})

    ctx = client.app.state.ctx
    expired = ctx.service.sweep_timeouts(timeout_seconds=0)
    assert expired == ["INC-TEST-3"]

    detail = client.get("/api/cases/INC-TEST-3").json()
    assert detail["case"]["status"] == "timeout"
    assert detail["snapshot"]["action_result"] is None


def test_duplicate_case_returns_409(client):
    client.post("/api/cases", json={"case_id": "INC-TEST-4", "alert": SCAN})
    duplicate = client.post("/api/cases", json={"case_id": "INC-TEST-4", "alert": SCAN})
    assert duplicate.status_code == 409


def test_stream_case_pushes_node_events(client):
    with client.stream(
        "POST",
        "/api/cases/stream",
        json={"case_id": "INC-STREAM-1", "alert": SSH},
    ) as response:
        assert response.status_code == 200
        events = [
            json.loads(line[6:])
            for line in response.iter_lines()
            if line.startswith("data: ")
        ]

    assert any(event["type"] == "node" for event in events)
    assert events[-1]["type"] == "interrupted"
    detail = client.get("/api/cases/INC-STREAM-1").json()
    assert detail["case"]["status"] == "awaiting_approval"


def test_cancel_without_running_returns_409(client):
    client.post("/api/cases", json={"case_id": "INC-CANCEL-1", "alert": SCAN})
    response = client.post("/api/cases/INC-CANCEL-1/cancel")
    assert response.status_code == 409


def test_approve_completed_case_returns_409(client):
    client.post("/api/cases", json={"case_id": "INC-TEST-5", "alert": SCAN})
    response = client.post(
        "/api/cases/INC-TEST-5/approve", json={"approver": "alice"}
    )
    assert response.status_code == 409
