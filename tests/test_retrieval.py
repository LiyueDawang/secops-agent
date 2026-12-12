"""RAG 检索评测测试。"""

from __future__ import annotations

from pathlib import Path

from secops.agent.eval.retrieval import evaluate, load_queries
from secops.agent.rag import load_default

TASKS = Path(__file__).resolve().parents[1] / "eval" / "retrieval_tasks.jsonl"


class FakeKB:
    def search(self, query, top_k=5, mode=None):
        if mode == "bm25":
            return [{"doc_id": "a"}] if query == "q1" else [{"doc_id": "x"}]
        if mode == "vector":
            return (
                [{"doc_id": "x"}, {"doc_id": "a"}]
                if query == "q1"
                else [{"doc_id": "b"}]
            )
        return (
            [{"doc_id": "x"}, {"doc_id": "a"}]
            if query == "q1"
            else [{"doc_id": "b"}]
        )


def test_metrics_with_fake_kb():
    queries = [
        {"query": "q1", "expected_doc_id": "a"},
        {"query": "q2", "expected_doc_id": "b"},
    ]
    report = evaluate(FakeKB(), queries)
    assert report["modes"]["bm25"]["hit@1"] == 0.5
    assert report["modes"]["bm25"]["hit@3"] == 0.5
    assert report["modes"]["bm25"]["mrr"] == 0.5
    assert report["modes"]["vector"]["hit@1"] == 0.5
    assert report["modes"]["vector"]["hit@3"] == 1.0
    assert report["modes"]["vector"]["mrr"] == 0.75


def test_real_retrieval_set_hybrid_hits_top1():
    report = evaluate(load_default(), load_queries(TASKS))
    assert report["total"] == 22
    assert report["modes"]["hybrid"]["hit@1"] == 1.0
    assert report["modes"]["hybrid"]["mrr"] == 1.0
