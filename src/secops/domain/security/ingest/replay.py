"""把采集到的告警回放进分诊图。

    # 实验室模式：高危告警自动批准（只在靶场用）
    python -m secops.domain.security.ingest.replay --input lab/dataset/alerts.jsonl --auto-approve

    # 演练模式：高危停在审批，案件留在 awaiting
    python -m secops.domain.security.ingest.replay --input lab/dataset/alerts.jsonl

重复执行会跳过已存在的 case（case_id 由 Wazuh 告警 id 派生）。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Iterable, Sequence

from secops.app import build_app

_SAFE = re.compile(r"[^A-Za-z0-9_-]")

_DEFAULT_ACTION_BY_DECISION = {
    "auto_close": "close",
    "investigate": "investigate",
}


def load_alerts(path: str | Path) -> Iterable[dict[str, Any]]:
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            yield json.loads(line)


def case_id_for(alert: dict[str, Any]) -> str:
    raw_id = str((alert.get("wazuh") or {}).get("alert_id") or alert.get("ts") or "unknown")
    return "INC-" + _SAFE.sub("-", raw_id)[:64]


def _action_of(plan: dict[str, Any]) -> str:
    """优先用 plan 里真实的动作类型（block_ip / isolate_host / ...），别从 decision 猜。"""
    action = plan.get("action") or {}
    kind = action.get("kind")
    if kind:
        return str(kind)
    return _DEFAULT_ACTION_BY_DECISION.get(plan.get("decision"), "unknown")


def _write_prediction(handle, alert: dict[str, Any], case_id: str, result) -> None:
    """写一行预测，供评测脚本和 labels.jsonl 对齐。"""
    if handle is None:
        return
    values = result.values or {}
    classification = values.get("classification") or {}
    plan = values.get("plan") or {}
    record = {
        "wazuh_alert_id": (alert.get("wazuh") or {}).get("alert_id"),
        "case_id": case_id,
        "rule": alert.get("rule"),
        "is_true_positive": classification.get("is_true_positive"),
        "severity": classification.get("severity"),
        "action": _action_of(plan),
        "decision": plan.get("decision"),
        "status": values.get("status"),
    }
    handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def replay(
    alerts: Iterable[dict[str, Any]],
    store_path: str,
    checkpoint_path: str,
    auto_approve: bool = False,
    tenant: str = "tenant-lab",
    predictions_path: str | None = None,
) -> dict[str, Any]:
    app = build_app(store_path, checkpoint_path)
    predictions_handle = None
    if predictions_path:
        Path(predictions_path).parent.mkdir(parents=True, exist_ok=True)
        predictions_handle = open(predictions_path, "a", encoding="utf-8")

    stats: dict[str, Any] = {
        "total": 0,
        "skipped_existing": 0,
        "pending": 0,
        "auto_approved": 0,
        "closed": 0,
        "contained": 0,
        "rejected": 0,
        "timeout": 0,
        "findings": 0,
    }
    try:
        for alert in alerts:
            # 合规发现不进案件队列，单独沉淀到 findings
            if alert.get("rule") == "compliance_finding":
                app.store.upsert_finding_from_alert(alert, tenant)
                stats["findings"] += 1
                continue

            case_id = case_id_for(alert)
            if app.store.get_case(case_id) is not None:
                stats["skipped_existing"] += 1
                continue

            stats["total"] += 1
            result = app.service.open_case(case_id, tenant, alert)

            if result.status == "interrupted":
                if not auto_approve:
                    stats["pending"] += 1
                    _write_prediction(predictions_handle, alert, case_id, result)
                    continue
                result = app.service.decide(
                    case_id,
                    True,
                    approver="lab-auto",
                    note="lab replay 自动批准",
                )
                stats["auto_approved"] += 1

            status = str(result.values.get("status") or "unknown")
            stats[status] = stats.get(status, 0) + 1
            _write_prediction(predictions_handle, alert, case_id, result)

        ok, error = app.auditor.verify()
        stats["audit_ok"] = ok
        stats["audit_error"] = error
        stats["actions"] = app.store.action_count()
    finally:
        if predictions_handle is not None:
            predictions_handle.close()
        app.close()
    return stats


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="把归一化后的告警回放进分诊图")
    parser.add_argument("--input", required=True, help="alerts.jsonl")
    parser.add_argument("--store", default="data/replay.db")
    parser.add_argument("--checkpoints", default="data/replay-ckpt.db")
    parser.add_argument("--auto-approve", action="store_true", help="高危自动批准（仅限实验室）")
    parser.add_argument("--tenant", default="tenant-lab")
    parser.add_argument(
        "--predictions-out",
        default="data/predictions.jsonl",
        help="逐条预测输出，供 secops.agent.eval 与 labels 对齐",
    )
    args = parser.parse_args(argv)

    stats = replay(
        load_alerts(args.input),
        store_path=args.store,
        checkpoint_path=args.checkpoints,
        auto_approve=args.auto_approve,
        tenant=args.tenant,
        predictions_path=args.predictions_out,
    )
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0 if stats.get("audit_ok") else 1


if __name__ == "__main__":
    sys.exit(main())

