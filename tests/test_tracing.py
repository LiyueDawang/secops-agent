"""运行轨迹测试：节点记录、等待/完成状态、API、开关。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from secops.platform.api.app import create_app
from secops.app import build_app
from secops.platform.auth.passwords import hash_password
from secops.agent.guardrails.cancellation import CancelRegistry, RunCancelled

PASSWORD = "Passw0rd!"
SSH = {
    "rule": "ssh_bruteforce",
    "host": "web-01",
    "src_ip": "172.19.0.4",
    "severity_hint": "high",
    "frequency": 8,
}


def test_trace_lifecycle(tmp_path):
    app = build_app(
        str(tmp_path / "store.db"),
        str(tmp_path / "ckpt.db"),
    )
    try:
        app.service.open_case("INC-TRACE-1", "t1", SSH)

        run = app.store.get_run("INC-TRACE-1", "t1")
        assert run is not None
        assert run["status"] == "waiting_approval"
        steps = app.store.get_run_steps("INC-TRACE-1")
        assert [step["node"] for step in steps][:6] == [
            "normalize",
            "enrich",
            "classify",
            "remember",
            "retrieve",
            "decide",
        ]
        approval = next(step for step in steps if step["node"] == "approval")
        assert approval["status"] == "interrupted"

        app.service.decide("INC-TRACE-1", True, approver="alice")

        run = app.store.get_run("INC-TRACE-1", "t1")
        assert run["status"] == "contained"
        assert run["finished_at"] is not None
        assert run["duration_ms"] is not None

        steps = app.store.get_run_steps("INC-TRACE-1")
        assert "execute" in [step["node"] for step in steps]
        assert "finalize" in [step["node"] for step in steps]
        assert all(step["duration_ms"] >= 0 for step in steps)
    finally:
        app.close()


def test_trace_can_be_disabled(tmp_path):
    app = build_app(
        str(tmp_path / "store.db"),
        str(tmp_path / "ckpt.db"),
        tracing=False,
    )
    try:
        app.service.open_case("INC-TRACE-2", "t1", SSH)
        assert app.store.get_run("INC-TRACE-2", "t1") is None
    finally:
        app.close()


def test_cancel_registry_raises_before_node():
    registry = CancelRegistry()
    registry.begin("run-1")
    assert registry.request("run-1") is True
    assert registry.request("missing") is False

    guarded = registry.wrap_node("classify", lambda state: {"ok": True})
    with pytest.raises(RunCancelled):
        guarded({"case_id": "run-1"})

    registry.end("run-1")
    assert registry.is_cancelled("run-1") is False


def test_runs_api_and_tenant_isolation(tmp_path):
    app = create_app(
        store_path=str(tmp_path / "store.db"),
        checkpoint_path=str(tmp_path / "ckpt.db"),
        sweep_interval=0,
    )
    with TestClient(app) as client:
        store = client.app.state.ctx.store
        store.create_user("admin", "t1", hash_password(PASSWORD), "admin")
        store.create_user("other", "t2", hash_password(PASSWORD), "admin")

        def headers(username):
            token = client.post(
                "/api/auth/login",
                json={"username": username, "password": PASSWORD},
            ).json()["token"]
            return {"Authorization": f"Bearer {token}"}

        admin = headers("admin")
        created = client.post(
            "/api/cases", json={"case_id": "INC-TRACE-3", "alert": SSH}, headers=admin
        )
        assert created.status_code == 200

        runs = client.get("/api/runs", headers=admin).json()["runs"]
        assert len(runs) == 1
        assert runs[0]["status"] == "waiting_approval"

        detail = client.get("/api/runs/INC-TRACE-3", headers=admin).json()
        assert len(detail["steps"]) >= 4
        assert detail["steps"][0]["node"] == "normalize"

        other = headers("other")
        assert client.get("/api/runs/INC-TRACE-3", headers=other).status_code == 404
        assert client.get("/api/runs", headers=other).json()["runs"] == []

        page = client.get("/runs")
        assert page.status_code == 200
        assert "运行轨迹" in page.text
