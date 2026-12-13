"""A2A 真实 HTTP 测试：card、task 生命周期、审批 resume、取消、幂等、loopback。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from secops.agent.a2a import A2AClient
from secops.platform.api.app import create_app

SSH = {
    "rule": "ssh_bruteforce",
    "host": "web-01",
    "src_ip": "203.0.113.5",
    "severity_hint": "high",
    "frequency": 8,
}
LOW = {
    "rule": "port_scan_internal",
    "host": "pc-07",
    "src_ip": "10.0.0.8",
    "severity_hint": "low",
}


def _make(tmp_path):
    app = create_app(
        store_path=str(tmp_path / "store.db"),
        checkpoint_path=str(tmp_path / "ckpt.db"),
        sweep_interval=0,
    )
    client = TestClient(app)
    transport_holder = {}

    def transport(method, path, body):
        headers = {"X-Tenant-Id": transport_holder.get("tenant", "t1")}
        kwargs = {"headers": headers}
        if body is not None:
            kwargs["json"] = body
        response = client.request(method, path, **kwargs)
        try:
            payload = response.json()
        except Exception:  # noqa: BLE001 - 非 JSON 响应
            payload = {"detail": response.text}
        return response.status_code, payload

    a2a = A2AClient("http://testserver", transport=transport)
    return app, client, a2a, transport_holder


def test_agent_card_schema(tmp_path):
    app, client, a2a, _ = _make(tmp_path)
    try:
        card = a2a.agent_card()
        assert card["name"] == "secops-agent"
        assert card["version"]
        assert {skill["id"] for skill in card["skills"]} == {
            "triage.alert",
            "investigate.case",
            "contain.propose",
        }
        assert client.get("/.well-known/agent.json").json() == card
    finally:
        app.state.ctx.core.close()


def test_create_low_risk_task_completes_with_artifact(tmp_path):
    app, client, a2a, _ = _make(tmp_path)
    try:
        task = a2a.create_task(LOW, task_id="A2A-LOW")
        assert task["state"] == "completed"
        assert task["case_status"] == "closed"
        assert task["artifacts"]
    finally:
        app.state.ctx.core.close()


def test_high_risk_task_enters_input_required(tmp_path):
    app, client, a2a, _ = _make(tmp_path)
    try:
        task = a2a.create_task(SSH, task_id="A2A-SSH")
        assert task["state"] == "input-required"
        assert task["input"]["action"]["kind"] == "block_ip"

        same = a2a.get_task("A2A-SSH")
        assert same["state"] == "input-required"
        assert same["input"]["action"]["target"] == "203.0.113.5"
    finally:
        app.state.ctx.core.close()


def test_resume_approve_completes_task(tmp_path):
    app, client, a2a, _ = _make(tmp_path)
    try:
        a2a.create_task(SSH, task_id="A2A-APPROVE")
        task = a2a.resume("A2A-APPROVE", approved=True, approver="alice")
        assert task["state"] == "completed"
        assert task["case_status"] == "contained"
        assert task["artifacts"][0]["parts"][0]["data"]["action_result"]["executed"] is True
        ok, error = app.state.ctx.core.auditor.verify()
        assert ok, error
    finally:
        app.state.ctx.core.close()


def test_resume_reject_marks_task_failed(tmp_path):
    app, client, a2a, _ = _make(tmp_path)
    try:
        a2a.create_task(SSH, task_id="A2A-REJECT")
        task = a2a.resume("A2A-REJECT", approved=False, note="误报")
        assert task["state"] == "failed"
        assert task["case_status"] == "rejected"
    finally:
        app.state.ctx.core.close()


def test_resume_on_completed_task_returns_409(tmp_path):
    app, client, a2a, _ = _make(tmp_path)
    try:
        a2a.create_task(LOW, task_id="A2A-DONE")
        response = client.post(
            "/tasks/A2A-DONE/resume",
            json={"approved": True},
            headers={"X-Tenant-Id": "t1"},
        )
        assert response.status_code == 409
    finally:
        app.state.ctx.core.close()


def test_cancel_interrupted_task_marks_cancelled(tmp_path):
    app, client, a2a, _ = _make(tmp_path)
    try:
        a2a.create_task(SSH, task_id="A2A-CANCEL")
        task = a2a.cancel("A2A-CANCEL")
        assert task["state"] == "cancelled"
        assert task["case_status"] == "cancelled"
        events = [event["event_type"] for event in app.state.ctx.core.auditor.events()]
        assert "case_cancelled" in events
    finally:
        app.state.ctx.core.close()


def test_cancel_completed_task_is_idempotent(tmp_path):
    app, client, a2a, _ = _make(tmp_path)
    try:
        a2a.create_task(LOW, task_id="A2A-CANCEL-DONE")
        task = a2a.cancel("A2A-CANCEL-DONE")
        assert task["state"] == "completed"
    finally:
        app.state.ctx.core.close()


def test_unknown_task_returns_404(tmp_path):
    app, client, a2a, _ = _make(tmp_path)
    try:
        response = client.get("/tasks/NOPE", headers={"X-Tenant-Id": "t1"})
        assert response.status_code == 404
        assert "不存在" in response.json()["detail"]
    finally:
        app.state.ctx.core.close()


def test_invalid_alert_returns_400(tmp_path):
    app, client, a2a, _ = _make(tmp_path)
    try:
        response = client.post(
            "/tasks",
            json={"task_id": "A2A-BAD", "alert": {"rule": "x"}},
            headers={"X-Tenant-Id": "t1"},
        )
        assert response.status_code == 400
        assert "缺少" in response.json()["detail"]
    finally:
        app.state.ctx.core.close()


def test_duplicate_create_is_idempotent(tmp_path):
    app, client, a2a, _ = _make(tmp_path)
    try:
        first = a2a.create_task(SSH, task_id="A2A-DUP")
        second = a2a.create_task(SSH, task_id="A2A-DUP")
        assert first["task_id"] == second["task_id"]
        assert first["state"] == second["state"] == "input-required"
        assert app.state.ctx.core.store.count_cases(tenant_id="t1") == 1
        runs = app.state.ctx.core.store.list_runs(tenant_id="t1")
        assert len(runs) == 1
    finally:
        app.state.ctx.core.close()


def test_tenant_header_isolates_tasks(tmp_path):
    app, client, a2a, holder = _make(tmp_path)
    try:
        a2a.create_task(LOW, task_id="A2A-TENANT")
        holder["tenant"] = "t2"
        assert client.get("/tasks/A2A-TENANT", headers={"X-Tenant-Id": "t2"}).status_code == 404
    finally:
        app.state.ctx.core.close()
