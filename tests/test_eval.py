"""评测指标与 replay 预测输出的测试。"""

from __future__ import annotations

import json

from secops.agent.eval import evaluate
from secops.domain.security.ingest.replay import replay
from secops.domain.security.ingest.wazuh import normalize


def test_evaluate_synthetic():
    labels = [
        {"wazuh_alert_id": "a", "is_true_positive": True, "severity": "high", "expected_action": "isolate_host", "attack": "ssh_bruteforce"},
        {"wazuh_alert_id": "b", "is_true_positive": True, "severity": "high", "expected_action": "isolate_host", "attack": "ssh_bruteforce"},
        {"wazuh_alert_id": "c", "is_true_positive": False, "severity": "low", "expected_action": "close", "attack": "port_scan_internal"},
        {"wazuh_alert_id": "d", "is_true_positive": True, "severity": "medium", "expected_action": "investigate", "attack": "web_scan"},
    ]
    predictions = [
        {"wazuh_alert_id": "a", "is_true_positive": True, "severity": "high", "action": "isolate_host", "rule": "ssh_bruteforce"},
        {"wazuh_alert_id": "b", "is_true_positive": False, "severity": "medium", "action": "isolate_host", "rule": "ssh_bruteforce"},
        {"wazuh_alert_id": "c", "is_true_positive": False, "severity": "low", "action": "close", "rule": "port_scan_internal"},
    ]

    report = evaluate(labels, predictions)

    assert report["labeled"] == 4
    assert report["matched"] == 3
    assert report["coverage"] == 0.75
    assert report["confusion"] == {"tp": 1, "fp": 0, "fn": 1, "tn": 1}
    assert report["precision"] == 1.0
    assert report["recall"] == 0.5
    assert report["f1"] == 0.667
    assert report["severity_exact"] == 0.667
    assert report["severity_within_one"] == 1.0
    assert report["action_accuracy"] == 1.0
    assert report["rule_accuracy"] == 1.0
    assert report["missing_predictions"] == ["d"]


def test_evaluate_empty_labels():
    report = evaluate([], [])
    assert report["labeled"] == 0
    assert report["coverage"] is None
    assert report["precision"] is None


SSH = {
    "timestamp": "2026-12-07T00:01:02.123+0000",
    "rule": {"level": 10, "description": "sshd brute force", "id": "5712", "firedtimes": 187, "groups": ["sshd", "authentication_failures"]},
    "agent": {"name": "web-01"},
    "id": "1701907262.123456",
    "data": {"srcip": "203.0.113.5"},
}

FIM = {
    "timestamp": "2026-12-07T00:03:00.000+0000",
    "rule": {"level": 7, "description": "File modified", "id": "550", "firedtimes": 1, "groups": ["syscheck"]},
    "agent": {"name": "db-01"},
    "id": "1701907380.000002",
}


def test_replay_writes_predictions(tmp_path):
    alerts = [normalize(SSH), normalize(FIM)]
    alerts_path = tmp_path / "alerts.jsonl"
    predictions_path = tmp_path / "predictions.jsonl"

    with open(alerts_path, "w", encoding="utf-8", newline="\n") as handle:
        for alert in alerts:
            handle.write(json.dumps(alert, ensure_ascii=False) + "\n")

    replay(
        alerts,
        store_path=str(tmp_path / "store.db"),
        checkpoint_path=str(tmp_path / "ckpt.db"),
        auto_approve=True,
        predictions_path=str(predictions_path),
    )

    rows = [json.loads(line) for line in predictions_path.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 2
    assert rows[0]["rule"] == "ssh_bruteforce"
    assert rows[0]["is_true_positive"] is True
    assert rows[0]["action"] == "block_ip"
    assert rows[1]["rule"] == "fim_tamper"
    assert rows[1]["action"] == "investigate"
    assert rows[1]["status"] == "closed"
