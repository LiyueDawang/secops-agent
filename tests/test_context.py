"""上下文工程测试：预算裁剪、优先级、审批证据不可裁、集成到审批载荷。"""

from __future__ import annotations

from secops.agent.context import (
    PINNED_KINDS,
    ContextItem,
    build_context,
    estimate_tokens,
    triage_context,
)
from secops.app import build_app

SSH = {
    "rule": "ssh_bruteforce",
    "host": "web-01",
    "src_ip": "203.0.113.5",
    "severity_hint": "high",
    "frequency": 8,
}


def test_estimate_tokens_monotonic_and_zero_for_empty():
    assert estimate_tokens("") == 0
    assert estimate_tokens("abc") >= 1
    assert estimate_tokens("中文四个字") >= 4
    assert estimate_tokens("a" * 40) > estimate_tokens("a" * 4)


def test_pinned_evidence_survives_tiny_budget():
    items = [
        ContextItem("approval_evidence", "动作：block_ip → 203.0.113.5", priority=100),
        ContextItem("runbook", "运行手册：SSH 暴破处置", priority=30),
        ContextItem("rationale", "判定依据：高频失败", priority=40),
    ]
    bundle = build_context(items, budget=1)

    kinds = [item.kind for item in bundle.items]
    assert "approval_evidence" in kinds
    assert "runbook" not in kinds
    assert "rationale" not in kinds
    assert bundle.over_budget is True
    assert "省略" in bundle.summary and "runbook" in bundle.summary


def test_priority_decides_which_non_pinned_survives():
    items = [
        ContextItem("low", "低价值历史", priority=1),
        ContextItem("high", "关键处置计划", priority=90),
    ]
    bundle = build_context(items, budget=estimate_tokens("关键处置计划") + 1)
    assert [item.kind for item in bundle.items] == ["high"]
    assert "low" in [item.kind for item in bundle.dropped]


def test_build_context_keeps_original_order():
    items = [
        ContextItem("classification", "结论", priority=60),
        ContextItem("approval_evidence", "证据", priority=100),
    ]
    bundle = build_context(items, budget=1000)
    assert [item.kind for item in bundle.items] == ["classification", "approval_evidence"]


def test_triage_context_includes_evidence_and_runbook():
    bundle = triage_context(
        SSH,
        {"severity": "high", "is_true_positive": True, "confidence": 0.92, "rationale": "规则命中"},
        {"decision": "request_approval", "action": {"kind": "block_ip", "target": "203.0.113.5", "risk": "high"}},
        knowledge=[{"doc_id": "rb-ssh-brute", "title": "SSH 暴力破解处置"}],
        prior_cases=[{"case_id": "OLD-1", "status": "contained", "rule": "ssh_bruteforce", "host": "web-01"}],
    )
    assert set(PINNED_KINDS) & {item.kind for item in bundle.items}
    assert "block_ip" in bundle.text and "运行手册" in bundle.text and "历史先例" in bundle.text


def test_approval_payload_carries_context_usage(tmp_path, monkeypatch):
    monkeypatch.setenv("SECOPS_CONTEXT_BUDGET", "1")
    app = build_app(str(tmp_path / "store.db"), str(tmp_path / "ckpt.db"))
    try:
        result = app.service.open_case("INC-CTX-1", "t1", SSH)
        assert result.status == "interrupted"
        context = result.pending_approval["context"]
        assert context["over_budget"] is True
        assert "approval_evidence" in context["kept"]
        assert context["budget"] == 1
    finally:
        app.close()
