"""RAG 评估指标测试：precision/recall/coverage、Hit@k、50 条评估集完整性。"""

from __future__ import annotations

import json
from pathlib import Path

from secops.agent.eval.rag_metrics import (
    answer_coverage,
    context_precision,
    context_recall,
    evaluate_rag,
)

ROOT = Path(__file__).resolve().parents[1]


def test_context_precision_and_recall():
    assert context_precision(["a", "b"], ["a"]) == 0.5
    assert context_precision([], ["a"]) == 0.0
    assert context_recall(["a", "b"], ["a", "c"]) == 0.5
    assert context_recall([], []) == 1.0


def test_answer_coverage_counts_shared_terms():
    assert answer_coverage("块 边界", "文本切块要注意边界") > 0
    assert answer_coverage("", "anything") == 1.0
    assert answer_coverage("完全无关的词语", "上下文里没有这些词") == 0.0


def test_evaluate_rag_hit_and_metrics():
    docs = [
        {"doc_id": "d1", "title": "t1", "content": "SSH 暴破 处置 封禁"},
        {"doc_id": "d2", "title": "t2", "content": "文件 完整性 篡改"},
    ]

    def fake_search(query, top_k=3):
        return docs if query == "ssh" else [docs[1]]

    report = evaluate_rag(
        [
            {"query": "ssh", "expected_doc_id": "d1"},
            {"query": "fim", "expected_doc_id": "d1"},
        ],
        fake_search,
        top_k=2,
    )
    assert report["hit@1"] == 0.5
    assert report["hit@k"] == 0.5
    # 第一条 [d1,d2] 精度 0.5；第二条 [d2] 精度 0；均值 0.25
    assert report["context_precision"] == 0.25
    assert 0 <= report["answer_coverage"] <= 1


def test_rag_eval_dataset_has_50_valid_items():
    tasks = [
        json.loads(line)
        for line in (ROOT / "eval" / "rag_eval_tasks.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(tasks) == 50
    runbooks = {
        doc["doc_id"]
        for doc in (
            json.loads(line)
            for line in (ROOT / "src" / "secops" / "agent" / "rag" / "runbooks.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
            if line.strip()
        )
    }
    assert all(task["expected_doc_id"] in runbooks for task in tasks)
    assert all(task["query"].strip() for task in tasks)
