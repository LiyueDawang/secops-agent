"""RRF 融合与 query 扩展测试。"""

from __future__ import annotations

from secops.knowledge import load_default
from secops.knowledge.query_expansion import expand_query
from secops.knowledge.rrf import rrf_fuse


def test_rrf_fuse_accumulates_across_paths():
    # doc-a 在两路都排第一：2/(60+1)；doc-b 只在第二路排第二：1/(60+2)
    scores = rrf_fuse([["doc-a", "doc-c"], ["doc-a", "doc-b"]])
    assert abs(scores["doc-a"] - 2 / 61) < 1e-9
    assert abs(scores["doc-b"] - 1 / 62) < 1e-9
    assert "doc-c" in scores


def test_expand_query_is_deterministic_and_capped():
    variants = expand_query("ssh_bruteforce high", max_queries=3)
    assert variants[0] == "ssh_bruteforce high"
    assert len(variants) == 3
    assert expand_query("ssh_bruteforce high", max_queries=3) == variants
    # 没有触发词的 query 只返回原样
    assert expand_query("没有关键词") == ["没有关键词"]


def test_expansion_does_not_match_word_fragments():
    # "ssh" 不能命中 "sshd" 的片段，否则会生成 "sshdd" 这类垃圾变体；
    # sshd↔ssh 是同义词替换，属于合法变体。
    variants = expand_query("sshd brute force high", max_queries=3)
    assert variants[0] == "sshd brute force high"
    assert all("sshdd" not in variant for variant in variants)
    assert any(variant != variants[0] for variant in variants)


def test_hybrid_rrf_keeps_top_hit_and_exposes_score_parts():
    hits = load_default().search("ssh_bruteforce high", mode="hybrid", fusion="rrf")
    top = hits[0]
    assert top["doc_id"] == "rb-ssh-brute"
    assert set(top["score_parts"]) == {"bm25", "vector", "exact"}
    # RRF 总分 = 各路贡献之和
    assert abs(top["score"] - sum(top["score_parts"].values())) < 0.001


def test_hybrid_rrf_with_expansion_recalls_synonym_hits():
    hits = load_default().search(
        "sshd brute force high", mode="hybrid", fusion="rrf", expand=True
    )
    assert hits and hits[0]["doc_id"] == "rb-ssh-brute"
    # 纯 RRF 不开扩展：语义差一路，词法靠 tag 兜底也应命中
    hits = load_default().search("sshd brute force", mode="hybrid", fusion="rrf")
    assert hits[0]["doc_id"] == "rb-ssh-brute"


def test_linear_mode_unchanged_without_expansion():
    hits = load_default().search("ssh_bruteforce high", mode="hybrid", fusion="linear")
    top = hits[0]
    assert top["doc_id"] == "rb-ssh-brute"
    assert set(top["score_parts"]) == {"bm25", "vector", "exact"}
    assert top["score_parts"]["exact"] == 1.0


def test_unknown_fusion_raises():
    import pytest

    with pytest.raises(ValueError):
        load_default().search("ssh", mode="hybrid", fusion="made-up")
