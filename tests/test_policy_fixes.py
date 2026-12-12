"""盲测 v1 两个缺口的修复与回归。"""

from __future__ import annotations

from secops.domain.security.workflow.classifier import RuleBasedClassifier
from secops.app import build_app


def test_ssh_aggregation_escalates_low_hint():
    result = RuleBasedClassifier().classify(
        {
            "rule": "ssh_bruteforce",
            "severity_hint": "low",
            "frequency": 8,
        },
        {"criticality": "high"},
        {"reputation": "malicious"},
    )
    assert result["severity"] == "high"
    assert result["is_true_positive"] is True


def test_unknown_malicious_escalates_by_asset():
    classifier = RuleBasedClassifier()
    alert = {
        "rule": "unknown",
        "severity_hint": "medium",
    }
    low = classifier.classify(
        alert, {"criticality": "low"}, {"reputation": "malicious"}
    )
    assert low["severity"] == "medium"
    assert low["is_true_positive"] is True

    critical = classifier.classify(
        alert, {"criticality": "critical"}, {"reputation": "malicious"}
    )
    assert critical["severity"] == "high"

    benign = classifier.classify(
        alert, {"criticality": "low"}, {"reputation": "internal"}
    )
    assert benign["severity"] == "low"
    assert benign["is_true_positive"] is False


def test_unknown_malicious_routes_to_investigation(tmp_path):
    app = build_app(
        str(tmp_path / "store.db"),
        str(tmp_path / "ckpt.db"),
    )
    try:
        result = app.service.open_case(
            "INC-UNKNOWN-1",
            "t1",
            {
                "rule": "unknown",
                "host": "pc-07",
                "src_ip": "203.0.113.5",
                "severity_hint": "medium",
            },
        )
        assert result.status == "completed"
        assert result.values["plan"]["decision"] == "investigate"
        assert result.values["classification"]["severity"] == "medium"
    finally:
        app.close()
