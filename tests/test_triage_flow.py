"""P1 垂直切片的验收测试。

覆盖的不是“图能跑”，而是企业真正会踩的几件事：
    低危自动关单 / 高危中断 / 批准执行 / 拒绝不执行 / 超时 /
    重复 resume / 动作幂等 / 进程重启后恢复 / 审计篡改与删行
"""

from __future__ import annotations

import pytest

from secops.app import build_app

SSH = {
    "rule": "ssh_bruteforce",
    "host": "web-01",
    "src_ip": "203.0.113.5",
    "severity_hint": "high",
    "count": 187,
    "ts": "2026-12-06T14:01:00Z",
}

SCAN = {
    "rule": "port_scan_internal",
    "host": "pc-07",
    "src_ip": "10.0.0.8",
    "severity_hint": "low",
    "count": 3,
    "ts": "2026-12-06T14:05:00Z",
}

FIM = {
    "rule": "fim_tamper",
    "host": "db-01",
    "src_ip": "198.51.100.23",
    "severity_hint": "high",
    "path": "/etc/passwd",
    "ts": "2026-12-06T14:09:00Z",
}


@pytest.fixture()
def app(tmp_path):
    application = build_app(str(tmp_path / "store.db"), str(tmp_path / "ckpt.db"))
    yield application
    application.close()


def test_low_risk_auto_closed(app):
    result = app.service.open_case("c-scan", "t1", SCAN)

    assert result.status == "completed"
    assert result.values["status"] == "closed"
    assert app.store.get_case("c-scan")["status"] == "closed"
    assert app.store.action_count("c-scan") == 0

    ok, error = app.auditor.verify()
    assert ok, error
    assert [e["event_type"] for e in app.auditor.events()] == ["case_closed"]


def test_high_risk_interrupts_then_approve(app):
    result = app.service.open_case("c-ssh", "t1", SSH)

    assert result.status == "interrupted"
    pending = result.pending_approval
    assert pending is not None
    assert pending["action"]["kind"] == "block_ip"
    assert pending["action"]["target"] == "203.0.113.5"
    assert pending["severity"] == "high"
    # 图停在审批，业务状态进入等待态
    assert app.store.get_case("c-ssh")["status"] == "awaiting_approval"

    resumed = app.service.decide("c-ssh", True, approver="alice", note="确认")

    assert resumed.status == "completed"
    assert resumed.values["status"] == "contained"
    assert app.store.get_case("c-ssh")["status"] == "contained"
    assert app.store.action_count("c-ssh") == 1
    assert [e["event_type"] for e in app.auditor.events()] == [
        "action_executed",
        "case_closed",
    ]

    ok, error = app.auditor.verify()
    assert ok, error


def test_reject_does_not_execute(app):
    app.service.open_case("c-ssh", "t1", SSH)

    result = app.service.decide("c-ssh", False, approver="bob", note="业务方确认是误报")

    assert result.values["status"] == "rejected"
    assert app.store.get_case("c-ssh")["status"] == "rejected"
    assert app.store.action_count("c-ssh") == 0


def test_timeout_does_not_execute(app):
    app.service.open_case("c-ssh", "t1", SSH)

    result = app.service.decide("c-ssh", None, reason="审批超时（900s）")

    assert result.values["status"] == "timeout"
    assert app.store.action_count("c-ssh") == 0


def test_duplicate_resume_is_noop(app):
    app.service.open_case("c-ssh", "t1", SSH)
    app.service.decide("c-ssh", True, approver="alice")

    # 同一个已完成线程再 resume：不重放、不重复执行
    again = app.runtime.resume("c-ssh", {"approved": True, "approver": "alice"})

    assert again.status == "completed"
    assert app.store.action_count("c-ssh") == 1
    assert len(app.auditor.events()) == 2


def test_action_ledger_is_idempotent(app):
    app.service.open_case("c-ssh", "t1", SSH)
    app.service.decide("c-ssh", True, approver="alice")

    action = {
        "action_id": "block_ip-1",
        "kind": "block_ip",
        "target": "203.0.113.5",
        "risk": "high",
    }
    duplicate = app.tools.execute_action("c-ssh", action, "c-ssh:block_ip-1")

    assert duplicate["executed"] is False
    assert duplicate["duplicate"] is True
    assert app.store.action_count("c-ssh") == 1


def test_failed_logon_scales_with_count(app):
    few = dict(SSH, rule="failed_logon", host="pc-07", src_ip="192.168.56.50", count=2)
    result = app.service.open_case("c-win-low", "t1", few)
    assert result.values["status"] == "closed"

    many = dict(few, count=1, frequency=15)
    result = app.service.open_case("c-win-high", "t1", many)
    assert result.status == "interrupted"
    assert result.pending_approval["action"]["kind"] == "block_ip"


def test_fim_goes_to_investigation_not_isolation(app):
    """文件篡改先取证，不自动隔离主机。"""
    result = app.service.open_case("c-fim", "t1", FIM)

    assert result.status == "completed"
    assert result.values["plan"]["decision"] == "investigate"
    assert app.store.get_case("c-fim")["status"] == "closed"
    assert app.store.action_count("c-fim") == 0


def test_crash_recovery_resumes_from_checkpoint(tmp_path):
    store_path = str(tmp_path / "store.db")
    checkpoint_path = str(tmp_path / "ckpt.db")

    first = build_app(store_path, checkpoint_path)
    try:
        interrupted = first.service.open_case("c-ssh", "t1", SSH)
        assert interrupted.status == "interrupted"
    finally:
        first.close()  # 相当于进程被杀

    second = build_app(store_path, checkpoint_path)
    try:
        snapshot = second.runtime.snapshot("c-ssh")
        assert snapshot.status == "interrupted"

        resumed = second.service.decide("c-ssh", True, approver="carol")

        assert resumed.values["status"] == "contained"
        assert second.store.action_count("c-ssh") == 1
        ok, error = second.auditor.verify()
        assert ok, error
    finally:
        second.close()


def test_audit_tamper_detected(app):
    app.service.open_case("c-scan", "t1", SCAN)
    app.service.open_case("c-ssh", "t1", SSH)

    app.store.tamper_payload(1, '{"outcome":"anything"}')

    ok, error = app.auditor.verify()
    assert not ok
    assert "篡改" in (error or "")


def test_audit_deletion_detected(app):
    # 两个案件都跑到终态，链上才有两条以上事件
    app.service.open_case("c-scan-1", "t1", SCAN)
    app.service.open_case("c-scan-2", "t1", SCAN)

    app.store.delete_audit(1)

    ok, error = app.auditor.verify()
    assert not ok
    assert "断链" in (error or "")
