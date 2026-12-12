"""RAG 检索评测：Hit@1 / Hit@3 / MRR，对比 BM25、向量、hybrid rerank。

    python -m secops.agent.eval.retrieval \
        --tasks eval/retrieval_tasks.jsonl --json-out data/retrieval-eval.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence

from secops.agent.rag import load_default


def load_queries(path: str | Path) -> list[dict[str, Any]]:
    queries = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                queries.append(json.loads(line))
    return queries


def _metrics(ranks: list[int | None]) -> dict[str, float]:
    total = len(ranks) or 1
    hit1 = sum(1 for rank in ranks if rank == 1) / total
    hit3 = sum(1 for rank in ranks if rank is not None and rank <= 3) / total
    mrr = sum(1 / rank for rank in ranks if rank) / total
    return {
        "hit@1": round(hit1, 3),
        "hit@3": round(hit3, 3),
        "mrr": round(mrr, 3),
    }


def evaluate(
    kb: Any,
    queries: list[dict[str, Any]],
    top_k: int = 5,
    fusion: str = "linear",
    expand: bool = False,
) -> dict[str, Any]:
    # 默认 fusion=linear 时保持历史三行基线（bm25/vector/hybrid）不变；
    # fusion=rrf 追加 hybrid-rrf 行；--expand 再追加 hybrid-rrf-expand 行。
    modes = (
        ("bm25", "vector", "hybrid")
        if fusion == "linear"
        else ("bm25", "vector", "hybrid", "hybrid-rrf")
    )
    modes = (*modes, "hybrid-rrf-expand") if expand else modes
    details: dict[str, list[dict[str, Any]]] = {mode: [] for mode in modes}
    ranks: dict[str, list[int | None]] = {mode: [] for mode in modes}

    for query in queries:
        expected = query["expected_doc_id"]
        for mode in modes:
            if mode == "hybrid-rrf":
                hits = kb.search(
                    query["query"], top_k=top_k, mode="hybrid", fusion="rrf"
                )
            elif mode == "hybrid-rrf-expand":
                hits = kb.search(
                    query["query"],
                    top_k=top_k,
                    mode="hybrid",
                    fusion="rrf",
                    expand=True,
                )
            else:
                hits = kb.search(query["query"], top_k=top_k, mode=mode)
            ids = [hit["doc_id"] for hit in hits]
            rank = ids.index(expected) + 1 if expected in ids else None
            ranks[mode].append(rank)
            details[mode].append(
                {
                    "query": query["query"],
                    "expected": expected,
                    "rank": rank,
                    "top": ids[:3],
                }
            )

    return {
        "total": len(queries),
        "fusion": fusion,
        "expand": expand,
        "modes": {
            mode: {
                **_metrics(ranks[mode]),
                "details": details[mode],
            }
            for mode in modes
        },
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = ["| 模式 | Hit@1 | Hit@3 | MRR |", "|---|---|---|---|"]
    for mode in report["modes"]:
        metrics = report["modes"][mode]
        lines.append(
            f'| {mode} | {metrics["hit@1"]} | {metrics["hit@3"]} | {metrics["mrr"]} |'
        )
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="RAG 检索质量评测")
    parser.add_argument("--tasks", default="eval/retrieval_tasks.jsonl")
    parser.add_argument("--json-out", default="data/retrieval-eval.json")
    parser.add_argument("--fusion", default="linear", choices=["linear", "rrf"])
    parser.add_argument("--expand", action="store_true", help="开启 query 扩展")
    args = parser.parse_args(argv)

    report = evaluate(
        load_default(),
        load_queries(args.tasks),
        fusion=args.fusion,
        expand=args.expand,
    )
    if args.json_out:
        Path(args.json_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json_out).write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    print(json.dumps({key: report[key] for key in ("total",)}, ensure_ascii=False))
    print(render_markdown(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())

