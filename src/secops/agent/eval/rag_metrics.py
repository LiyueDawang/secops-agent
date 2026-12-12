"""RAG 评估指标：context precision/recall、answer coverage、Hit@k。

为什么不用 RAGAS：RAGAS 依赖 LLM 判分（faithfulness 等），本项目要求离线、
可复现、零外部调用。这里用**词面重合**做保守代理指标：
- context precision：检索结果里有多少比例是相关的（噪声比例的反面）；
- context recall：相关文档有多少被召回（漏召回的反面）；
- answer coverage：答案里的词有多少能在上下文里找到（粗略 faithfulness 代理）；
- Hit@k：期望文档是否出现在前 k（与检索评测口径一致）。

边界：词面指标对同义改写不敏感，只能做回归门槛，不能替代人工/LLM 评估。
"""

from __future__ import annotations

from typing import Any, Iterable, Sequence

from secops.agent.rag import tokenize


def _token_set(text: str) -> set[str]:
    """分词后去单字噪声（数字/单字母），保留有信息量的词。"""
    return {token for token in tokenize(text) if len(token) > 1}


def context_precision(retrieved: Sequence[str], relevant: Iterable[str]) -> float:
    """检索结果中相关文档占比；空检索记 0（没有证据就是没精度）。"""
    if not retrieved:
        return 0.0
    relevant_set = set(relevant)
    return sum(1 for doc_id in retrieved if doc_id in relevant_set) / len(retrieved)


def context_recall(retrieved: Sequence[str], relevant: Iterable[str]) -> float:
    """相关文档的召回比例；没有相关文档时记 1（无漏召回）。"""
    relevant_set = set(relevant)
    if not relevant_set:
        return 1.0
    return len(relevant_set & set(retrieved)) / len(relevant_set)


def answer_coverage(answer: str, context: str) -> float:
    """答案词在上下文中的覆盖率：粗略的"有据可依"指标。"""
    answer_tokens = _token_set(answer)
    if not answer_tokens:
        return 1.0
    context_tokens = _token_set(context)
    return len(answer_tokens & context_tokens) / len(answer_tokens)


def evaluate_rag(
    tasks: list[dict[str, Any]],
    search,
    top_k: int = 3,
) -> dict[str, Any]:
    """对 (query, expected_doc_id) 任务集跑检索并汇总指标。

    search(query, top_k) 返回 [{doc_id, title, content, ...}]；
    answer 用期望文档的标题/正文作为参考（没有生成模型时的替代）。
    """
    details = []
    precisions: list[float] = []
    recalls: list[float] = []
    coverages: list[float] = []
    ranks: list[int | None] = []

    for task in tasks:
        expected = task["expected_doc_id"]
        hits = search(task["query"], top_k=top_k)
        ids = [hit["doc_id"] for hit in hits]
        rank = ids.index(expected) + 1 if expected in ids else None
        ranks.append(rank)

        precision = context_precision(ids, [expected])
        recall = context_recall(ids, [expected])
        context_text = "\n".join(hit.get("content", "") for hit in hits)
        preview = task.get("answer") or next(
            (hit["content"] for hit in hits if hit["doc_id"] == expected), ""
        )
        coverage = answer_coverage(preview, context_text)
        precisions.append(precision)
        recalls.append(recall)
        coverages.append(coverage)

        details.append(
            {
                "query": task["query"],
                "expected": expected,
                "rank": rank,
                "top": ids,
                "precision": round(precision, 3),
                "recall": round(recall, 3),
                "coverage": round(coverage, 3),
            }
        )

    total = len(tasks) or 1
    return {
        "total": len(tasks),
        "top_k": top_k,
        "hit@1": round(sum(1 for rank in ranks if rank == 1) / total, 3),
        "hit@k": round(
            sum(1 for rank in ranks if rank is not None and rank <= top_k) / total, 3
        ),
        "context_precision": round(sum(precisions) / total, 3),
        "context_recall": round(sum(recalls) / total, 3),
        "answer_coverage": round(sum(coverages) / total, 3),
        "details": details,
    }
