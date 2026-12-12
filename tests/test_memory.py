"""记忆节点测试：历史案件召回、注入审批/审计、租户与终态过滤。"""

from __future__ import annotations

from secops.agent.memory.case_memory import CaseMemory
from secops.app import build_app

SSH = {
    "rule": "ssh_bruteforce",
    "host": "web-01",
    "src_ip": "203.0.113.5",
    "severity_hint": "high",
    "frequency": 8,
}


def _seed(app, case_id, tenant="t1", status="contained", alert=None):
    app.store.upsert_case(case_id, tenant, alert or SSH, status=status)


def test_recall_matches_rule_host_or_src_ip(tmp_path):
    app = build_app(str(tmp_path / "store.db"), str(tmp_path / "ckpt.db"))
    try:
        _seed(app, "OLD-SAME-RULE", alert=dict(SSH, host="web-02", src_ip="1.1.1.1"))
        _seed(app, "OLD-SAME-HOST", alert=dict(SSH, rule="web_scan"))
        _seed(app, "OLD-UNRELATED", alert=dict(SSH, rule="fim_tamper", host="db-01", src_ip="2.2.2.2"))

        memory = CaseMemory(app.store, top_k=5)
        hits = memory.recall(SSH, "t1")

        ids = [hit["case_id"] for hit in hits]
        assert "OLD-SAME-RULE" in ids
        assert "OLD-SAME-HOST" in ids
        assert "OLD-UNRELATED" not in ids
        assert all(hit["status"] == "contained" for hit in hits)
    finally:
        app.close()


def test_recall_skips_non_terminal_and_other_tenants(tmp_path):
    app = build_app(str(tmp_path / "store.db"), str(tmp_path / "ckpt.db"))
    try:
        _seed(app, "PENDING", status="awaiting_approval")
        _seed(app, "OTHER-TENANT", tenant="t2")

        hits = CaseMemory(app.store, top_k=5).recall(SSH, "t1")
        ids = [hit["case_id"] for hit in hits]
        assert "PENDING" not in ids
        assert "OTHER-TENANT" not in ids
    finally:
        app.close()


def test_memory_injected_into_plan_and_approval(tmp_path):
    app = build_app(str(tmp_path / "store.db"), str(tmp_path / "ckpt.db"))
    try:
        _seed(app, "OLD-SSH-1")
        _seed(app, "OLD-SSH-2", alert=dict(SSH, host="web-02"))

        result = app.service.open_case("NEW-SSH", "t1", SSH)

        assert result.status == "interrupted"
        prior_ids = {
            item["case_id"] for item in result.pending_approval.get("prior_cases", [])
        }
        assert prior_ids == {"OLD-SSH-1", "OLD-SSH-2"}
        assert result.values["plan"]["prior_cases"]["count"] == 2
        assert result.values["case_memory"][0]["case_id"] == "OLD-SSH-1"
    finally:
        app.close()


def test_memory_recorded_in_audit_trail(tmp_path):
    app = build_app(str(tmp_path / "store.db"), str(tmp_path / "ckpt.db"))
    try:
        _seed(app, "OLD-SSH-1")
        app.service.open_case("NEW-SSH", "t1", SSH)
        app.service.decide("NEW-SSH", True, approver="alice")

        closed = next(
            event for event in app.auditor.events() if event["event_type"] == "case_closed"
        )
        assert closed["payload"]["prior_cases"] == [
            {
                "case_id": "OLD-SSH-1",
                "rule": "ssh_bruteforce",
                "host": "web-01",
                "src_ip": "203.0.113.5",
                "status": "contained",
                "severity": None,
            }
        ]
    finally:
        app.close()


def test_memory_empty_when_no_prior_cases(tmp_path):
    app = build_app(str(tmp_path / "store.db"), str(tmp_path / "ckpt.db"))
    try:
        result = app.service.open_case("FRESH-SSH", "t1", SSH)
        assert result.pending_approval["prior_cases"] == []
        assert "prior_cases" not in result.values["plan"]
    finally:
        app.close()
