"""RAG 评估 CLI：跑 50 条评估集并输出 context precision/recall 报告。

    python -m secops.agent.eval.rag \
        --tasks eval/rag_eval_tasks.jsonl --json-out data/rag-eval.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

from secops.agent.eval.rag_metrics import evaluate_rag
from secops.agent.rag import load_default


def load_tasks(path: str | Path) -> list[dict[str, Any]]:
    tasks = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                tasks.append(json.loads(line))
    return tasks


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RAG 评估（context precision/recall）")
    parser.add_argument("--tasks", default="eval/rag_eval_tasks.jsonl")
    parser.add_argument("--json-out", default="data/rag-eval.json")
    parser.add_argument("--top-k", type=int, default=3)
    args = parser.parse_args(argv)

    report = evaluate_rag(load_tasks(args.tasks), load_default().search, top_k=args.top_k)
    if args.json_out:
        Path(args.json_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json_out).write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    summary = {key: report[key] for key in report if key != "details"}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
