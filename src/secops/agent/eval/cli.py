"""评测 CLI。

    python -m secops.agent.eval.cli \
        --labels lab/dataset/labels.jsonl \
        --predictions data/predictions.jsonl \
        --json-out data/eval-$(date +%Y%m%d).json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

from secops.agent.eval.metrics import evaluate


def load_jsonl(path: str | Path) -> list[dict[str, Any]]:
    file = Path(path)
    if not file.exists():
        return []
    items = []
    with open(file, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                items.append(json.loads(line))
    return items


def render_markdown(report: dict[str, Any]) -> str:
    confusion = report["confusion"]
    rows = [
        ("标注数", report["labeled"]),
        ("有预测的标注数", report["matched"]),
        ("覆盖率", report["coverage"]),
        ("TP / FP / FN / TN", f'{confusion["tp"]} / {confusion["fp"]} / {confusion["fn"]} / {confusion["tn"]}'),
        ("精确率", report["precision"]),
        ("召回率", report["recall"]),
        ("F1", report["f1"]),
        ("严重度完全命中", report["severity_exact"]),
        ("严重度误差 ≤1 档", report["severity_within_one"]),
        ("处置动作命中", report["action_accuracy"]),
        ("规则归类命中", report["rule_accuracy"]),
    ]
    lines = ["| 指标 | 值 |", "|---|---|"]
    lines += [f"| {name} | {value} |" for name, value in rows]
    if report["missing_predictions"]:
        lines.append("")
        lines.append("缺预测（前 20 条）：" + ", ".join(report["missing_predictions"]))
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="分诊离线评测")
    parser.add_argument("--labels", required=True)
    parser.add_argument("--predictions", required=True)
    parser.add_argument("--json-out", default="")
    args = parser.parse_args(argv)

    labels = load_jsonl(args.labels)
    predictions = load_jsonl(args.predictions)
    if not labels:
        print("labels 为空，先去标注", file=sys.stderr)
        return 2

    report = evaluate(labels, predictions)
    if args.json_out:
        Path(args.json_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json_out).write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    print(json.dumps(report, ensure_ascii=False, indent=2))
    print()
    print(render_markdown(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())

