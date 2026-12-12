"""合规工作流测试：finding 去重、状态、摘要、API、replay 分流。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from secops.platform.api.app import create_app
from secops.platform.auth.passwords import hash_password
from secops.domain.security.ingest.replay import replay
from secops.domain.security.ingest.wazuh import normalize
from secops.platform.store import Store
from secops.domain.security.compliance import catalog, map_control

PASSWORD = "Passw0rd!"

SCA_RAW = {
    "timestamp": "2026-12-07T00:08:00.000+0000",
    "rule": {
        "level": 7,
        "description": "CIS Benchmark: Ensure gpgcheck is globally activated.",
        "id": "19007",
        "firedtimes": 1,
        "groups": ["sca"],
    },
    "agent": {"name": "web-01"},
    "id": "1701907680.000005",
    "data": {
        "sca": {
            "scan_id": "257349960",
            "policy": "CIS Benchmark for Amazon Linux 2023 v1.0.0",
            "check": {
                "id": "31029",
                "title": "Ensure gpgcheck is globally activated",
                "compliance": {"cis": "1.2.2", "nist_800_53": "SI-2"},
                "remediation": "set gpgcheck=1",
            },
            "result": "failed",
        }
    },
}

SCA = normalize(SCA_RAW)
assert SCA is not None


def test_finding_upsert_dedupes_and_preserves_risk_acceptance(tmp_path):
    store = Store(str(tmp_path / "store.db"), control_catalog=catalog, control_mapper=map_control)
    try:
        key = store.upsert_finding_from_alert(SCA, "t1")
        assert store.get_finding(key)["status"] == "open"

        store.upsert_finding_from_alert(SCA, "t1")
        assert len(store.list_findings()) == 1

        store.set_finding_status(key, "risk_accepted")
        store.upsert_finding_from_alert(SCA, "t1")
        assert store.get_finding(key)["status"] == "risk_accepted"

        summary = store.compliance_summary()
        assert summary["total"] == 1
        assert summary["by_result"]["failed"] == 1
        assert summary["frameworks"]["cis"]["failed"] == 1
        assert len(summary["evidence_digest"]) == 64
    finally:
        store.close()


def test_control_mapping_and_task_lifecycle(tmp_path):
    store = Store(str(tmp_path / "store.db"), control_catalog=catalog, control_mapper=map_control)
    try:
        store.seed_controls()
        assert len(store.list_controls()) >= 16

        key = store.upsert_finding_from_alert(SCA, "t1")
        finding = store.get_finding(key)
        assert finding["control_id"] == "8.1.4.4"

        summary = store.control_summary("t1")
        control = next(
            item for item in summary["controls"] if item["control_id"] == "8.1.4.4"
        )
        assert control["total"] == 1
        assert control["failed"] == 1

        task = store.create_task(key, "t1", "alice", "2026-12-31", "升级基线")
        assert task["status"] == "open"
        assert task["owner"] == "alice"

        reused = store.create_task(key, "t1", "bob", "2026-12-30")
        assert reused["task_id"] == task["task_id"]
        assert reused["owner"] == "bob"

        done = store.update_task(task["task_id"], "t1", status="done")
        assert done["status"] == "done"

        task_summary = store.task_summary("t1")
        assert task_summary["total"] == 1
        assert task_summary["by_status"]["done"] == 1
        assert task_summary["overdue"] == 0
    finally:
        store.close()


def test_replay_routes_compliance_to_findings(tmp_path):
    store_path = str(tmp_path / "store.db")
    stats = replay(
        [SCA],
        store_path=store_path,
        checkpoint_path=str(tmp_path / "ckpt.db"),
    )
    assert stats["findings"] == 1
    assert stats["total"] == 0

    store = Store(store_path, control_catalog=catalog, control_mapper=map_control)
    try:
        assert store.count_cases() == 0
        assert len(store.list_findings()) == 1
    finally:
        store.close()


def test_compliance_api(tmp_path):
    app = create_app(
        store_path=str(tmp_path / "store.db"),
        checkpoint_path=str(tmp_path / "ckpt.db"),
        sweep_interval=0,
    )
    with TestClient(app) as client:
        store = client.app.state.ctx.store
        store.create_user("admin", "t1", hash_password(PASSWORD), "admin")
        token = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": PASSWORD},
        ).json()["token"]
        client.headers.update({"Authorization": f"Bearer {token}"})

        key = store.upsert_finding_from_alert(SCA, "t1")

        findings = client.get("/api/compliance/findings").json()
        assert findings["count"] == 1
        assert findings["findings"][0]["check_id"] == "31029"

        summary = client.get("/api/compliance/summary").json()
        assert summary["total"] == 1

        controls = client.get("/api/compliance/controls").json()
        assert len(controls["controls"]) >= 16

        posture = client.get("/api/compliance/posture").json()
        assert posture["findings"]["total"] == 1
        assert posture["tasks"]["total"] == 0

        task = client.post(
            f"/api/compliance/findings/{key}/task",
            json={"owner": "alice", "due_date": "2026-12-31", "note": "排期"},
        ).json()["task"]
        assert task["status"] == "open"

        updated = client.patch(
            f"/api/compliance/tasks/{task['task_id']}",
            json={"status": "in_progress"},
        ).json()["task"]
        assert updated["status"] == "in_progress"

        posture = client.get("/api/compliance/posture").json()
        assert posture["tasks"]["total"] == 1
        assert posture["tasks"]["by_status"]["in_progress"] == 1

        changed = client.post(
            f"/api/compliance/findings/{key}/status",
            json={"status": "acknowledged", "actor": "alice", "note": "排期修复"},
        ).json()
        assert changed["finding"]["status"] == "acknowledged"

        filtered = client.get(
            "/api/compliance/findings?framework=cis"
        ).json()
        assert filtered["count"] == 1

        audit = client.get("/api/audit/verify").json()
        assert audit["ok"] is True
        event_types = {event["event_type"] for event in audit["events"]}
        assert "compliance_status_changed" in event_types
        assert "compliance_task_assigned" in event_types
        assert "compliance_task_updated" in event_types

        page = client.get("/compliance")
        assert page.status_code == 200
        assert "合规" in page.text

