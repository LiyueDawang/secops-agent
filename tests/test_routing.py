"""意图路由测试：规则命中、LLM 判型、低置信兜底、接入服务层。"""

from __future__ import annotations

from secops.agent.routing import ROUTES, IntentRule, route_alert, routing_enabled
from secops.app import build_app

SSH = {
    "rule": "ssh_bruteforce",
    "host": "web-01",
    "src_ip": "203.0.113.5",
    "severity_hint": "high",
    "frequency": 8,
}


def test_rule_hit_routes_ssh_to_triage():
    decision = route_alert(SSH)
    assert decision.intent == "incident_ssh"
    assert decision.route == "triage"
    assert decision.confidence >= 0.8
    assert "ssh_bruteforce" in decision.reason


def test_compliance_rule_routes_to_compliance():
    decision = route_alert({"rule": "compliance_finding", "host": "db-01", "description": "CIS Benchmark"})
    assert decision.route == "compliance"
    assert decision.intent == "compliance"


def test_unknown_alert_falls_back_to_triage():
    decision = route_alert({"rule": "weird_rule", "host": "x", "description": "mystery"})
    assert decision.route == "triage"
    assert decision.intent == "unknown"
    assert decision.confidence < 0.6
    assert "兜底" in decision.reason


def test_llm_router_can_choose_investigation_when_confident():
    decision = route_alert(
        {"rule": "weird_rule", "host": "x"},
        llm_router=lambda alert: {
            "intent": "needs_investigation",
            "route": "investigation",
            "confidence": 0.91,
            "reason": "未知行为",
        },
    )
    assert decision.route == "investigation"
    assert decision.confidence == 0.91


def test_llm_low_confidence_falls_back_to_triage():
    decision = route_alert(
        {"rule": "weird_rule", "host": "x"},
        llm_router=lambda alert: {"intent": "x", "route": "investigation", "confidence": 0.3},
    )
    assert decision.route == "triage"
    assert "低置信度" in decision.reason


def test_llm_router_error_falls_back_to_triage():
    def broken(_alert):
        raise RuntimeError("model down")

    decision = route_alert({"rule": "weird_rule"}, llm_router=broken)
    assert decision.route == "triage"
    assert "LLM 路由失败" in decision.reason


def test_custom_rules_override_defaults():
    rules = (IntentRule("custom", "incident_custom", "investigation", ("weird_rule",), 0.95),)
    decision = route_alert({"rule": "weird_rule"}, rules=rules)
    assert decision.route == "investigation"
    assert decision.rule == "custom"


def test_routing_written_into_case_state(tmp_path, monkeypatch):
    monkeypatch.setenv("SECOPS_ROUTING", "1")
    app = build_app(str(tmp_path / "store.db"), str(tmp_path / "ckpt.db"))
    try:
        result = app.service.open_case("INC-ROUTE-1", "t1", SSH)
        assert result.values["routing"]["route"] == "triage"
        assert result.values["routing"]["intent"] == "incident_ssh"
    finally:
        app.close()


def test_routing_can_be_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv("SECOPS_ROUTING", "0")
    assert routing_enabled() is False
    app = build_app(str(tmp_path / "store.db"), str(tmp_path / "ckpt.db"))
    try:
        result = app.service.open_case("INC-ROUTE-2", "t1", SSH)
        assert "routing" not in result.values
    finally:
        app.close()
