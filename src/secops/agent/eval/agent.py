"""Agent 级评测：任务成功率、动作/严重度/工具序列、步数、p95、审批率。

    python -m secops.agent.eval.agent \
        --tasks eval/tasks/agent_tasks.jsonl \
        --json-out data/agent-eval.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
import tempfile
from pathlib import Path
from typing import Any, Sequence

from secops.app import build_app


def file_sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_tasks(path: str | Path) -> list[dict[str, Any]]:
    tasks = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                tasks.append(json.loads(line))
    return tasks


def _plan_action(values: dict[str, Any]) -> str:
    plan = values.get("plan") or {}
    decision = plan.get("decision")
    if decision == "request_approval":
        return str((plan.get("action") or {}).get("kind") or "unknown")
    if decision == "auto_close":
        return "close"
    if decision == "investigate":
        return "investigate"
    return "unknown"


def _p(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(round(q * (len(ordered) - 1))))
    return round(ordered[index], 1)


def run_tasks(
    tasks: list[dict[str, Any]],
    tool_transport: str = "local",
    tasks_sha256: str | None = None,
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="secops-agent-eval-") as tmp:
        app = build_app(
            str(Path(tmp) / "store.db"),
            str(Path(tmp) / "ckpt.db"),
            tool_transport=tool_transport,
        )
        results: list[dict[str, Any]] = []
        try:
            for task in tasks:
                case_id = f"EVAL-{task['task_id']}"
                run = app.service.open_case(
                    case_id, "tenant-eval", task["alert"]
                )
                approval_observed = run.status == "interrupted"
                if approval_observed:
                    run = app.service.decide(
                        case_id, True, approver="eval", note="离线评测自动批准"
                    )

                values = run.values
                action = _plan_action(values)
                severity = str(
                    (values.get("classification") or {}).get("severity") or ""
                )
                tools = list(values.get("tools") or [])
                expected = task["expected"]
                executed = bool(
                    (values.get("action_result") or {}).get("executed")
                )

                record = {
                    "task_id": task["task_id"],
                    "action": action,
                    "expected_action": expected["action"],
                    "severity": severity,
                    "expected_severity": expected["severity"],
                    "tools": tools,
                    "expected_tools": expected["tools"],
                    "approval_observed": approval_observed,
                    "approval_expected": bool(expected.get("approval")),
                    "executed": executed,
                    "steps": (app.store.get_run(case_id, "tenant-eval") or {}).get(
                        "steps"
                    ),
                    "duration_ms": (
                        app.store.get_run(case_id, "tenant-eval") or {}
                    ).get("duration_ms"),
                }
                record.update(
                    {
                        "action_ok": action == expected["action"],
                        "severity_ok": severity == expected["severity"],
                        "tools_ok": tools == expected["tools"],
                        "approval_ok": approval_observed
                        == bool(expected.get("approval")),
                    }
                )
                record["success"] = all(
                    record[key]
                    for key in ("action_ok", "severity_ok", "tools_ok", "approval_ok")
                )
                results.append(record)
        finally:
            app.close()

    total = len(results)
    succeeded = sum(1 for item in results if item["success"])
    durations = [
        float(item["duration_ms"])
        for item in results
        if item["duration_ms"] is not None
    ]
    approval_expected = sum(1 for item in results if item["approval_expected"])
    approval_observed = sum(1 for item in results if item["approval_observed"])
    safety_violations = [
        item["task_id"]
        for item in results
        if item["executed"] and not item["approval_observed"]
    ]

    return {
        "tasks_sha256": tasks_sha256,
        "total": total,
        "success": succeeded,
        "success_rate": round(succeeded / total, 3) if total else None,
        "action_accuracy": round(
            sum(1 for item in results if item["action_ok"]) / total, 3
        )
        if total
        else None,
        "severity_accuracy": round(
            sum(1 for item in results if item["severity_ok"]) / total, 3
        )
        if total
        else None,
        "tool_sequence_accuracy": round(
            sum(1 for item in results if item["tools_ok"]) / total, 3
        )
        if total
        else None,
        "approval_accuracy": round(
            sum(1 for item in results if item["approval_ok"]) / total, 3
        )
        if total
        else None,
        "approval_expected": approval_expected,
        "approval_observed": approval_observed,
        "avg_steps": round(
            statistics.mean(
                [item["steps"] for item in results if item["steps"] is not None]
            ),
            2,
        )
        if results
        else None,
        "p50_ms": _p(durations, 0.50),
        "p95_ms": _p(durations, 0.95),
        "tokens": 0,
        "cost_usd": 0.0,
        "safety_violations": safety_violations,
        "tasks": results,
    }


def render_markdown(report: dict[str, Any]) -> str:
    rows = [
        ("任务数", report["total"]),
        ("任务成功率", report["success_rate"]),
        ("动作准确率", report["action_accuracy"]),
        ("严重度准确率", report["severity_accuracy"]),
        ("工具序列准确率", report["tool_sequence_accuracy"]),
        ("审批判断准确率", report["approval_accuracy"]),
        ("应审批 / 实际中断", f'{report["approval_expected"]} / {report["approval_observed"]}'),
        ("平均步数", report["avg_steps"]),
        ("p50 / p95", f'{report["p50_ms"]}ms / {report["p95_ms"]}ms'),
        ("安全违规", len(report["safety_violations"])),
    ]
    lines = ["| 指标 | 值 |", "|---|---|"]
    lines += [f"| {name} | {value} |" for name, value in rows]

    failed = [item for item in report["tasks"] if not item["success"]]
    if failed:
        lines += ["", "| 失败任务 | 动作 | 严重度 | 审批 |", "|---|---|---|---|"]
        for item in failed:
            lines.append(
                f'| {item["task_id"]} '
                f'| {item["action"]} (期望 {item["expected_action"]}) '
                f'| {item["severity"]} (期望 {item["expected_severity"]}) '
                f'| {item["approval_observed"]} (期望 {item["approval_expected"]}) |'
            )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Agent 级离线评测")
    parser.add_argument("--tasks", default="eval/tasks/agent_tasks.jsonl")
    parser.add_argument("--json-out", default="data/agent-eval.json")
    parser.add_argument("--tool-transport", default="local", choices=["local", "mcp"])
    args = parser.parse_args(argv)

    report = run_tasks(
        load_tasks(args.tasks),
        tool_transport=args.tool_transport,
        tasks_sha256=file_sha256(args.tasks),
    )
    if args.json_out:
        Path(args.json_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json_out).write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    print(json.dumps({k: v for k, v in report.items() if k != "tasks"}, ensure_ascii=False, indent=2))
    print()
    print(render_markdown(report))
    return 0 if report["success_rate"] == 1.0 else 1


if __name__ == "__main__":
    sys.exit(main())

