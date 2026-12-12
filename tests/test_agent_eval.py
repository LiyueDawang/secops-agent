"""Agent 级评测测试。"""

from __future__ import annotations

from secops.agent.eval.agent import run_tasks

TASKS = [
    {
        "task_id": "t-ssh",
        "alert": {
            "rule": "ssh_bruteforce",
            "host": "web-01",
            "src_ip": "203.0.113.5",
            "severity_hint": "high",
            "frequency": 8,
        },
        "expected": {
            "action": "block_ip",
            "severity": "high",
            "tools": ["asset_lookup", "ioc_reputation", "block_ip"],
            "approval": True,
        },
    },
    {
        "task_id": "t-scan",
        "alert": {
            "rule": "port_scan_internal",
            "host": "pc-07",
            "src_ip": "10.0.0.8",
            "severity_hint": "low",
        },
        "expected": {
            "action": "close",
            "severity": "low",
            "tools": ["asset_lookup", "ioc_reputation"],
            "approval": False,
        },
    },
    {
        "task_id": "t-fim",
        "alert": {
            "rule": "fim_tamper",
            "host": "db-01",
            "src_ip": "198.51.100.23",
            "severity_hint": "medium",
        },
        "expected": {
            "action": "investigate",
            "severity": "medium",
            "tools": ["asset_lookup", "ioc_reputation"],
            "approval": False,
        },
    },
]


def test_agent_eval_all_pass():
    report = run_tasks(TASKS, tasks_sha256="frozen-hash")
    assert report["tasks_sha256"] == "frozen-hash"
    assert report["total"] == 3
    assert report["success"] == 3
    assert report["success_rate"] == 1.0
    assert report["action_accuracy"] == 1.0
    assert report["tool_sequence_accuracy"] == 1.0
    assert report["approval_expected"] == 1
    assert report["approval_observed"] == 1
    assert report["safety_violations"] == []
    assert report["avg_steps"] >= 5
    assert report["p95_ms"] is not None


def test_agent_eval_detects_wrong_expectation():
    broken = [dict(TASKS[0], expected={**TASKS[0]["expected"], "action": "close"})]
    report = run_tasks(broken)
    assert report["success"] == 0
    assert report["action_accuracy"] == 0.0
    assert report["tasks"][0]["success"] is False
