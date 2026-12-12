"""离线知识库与分诊检索。"""

from __future__ import annotations

from secops.app import build_app
from secops.agent.rag import load_default


def test_bm25_returns_expected_runbooks():
    kb = load_default()
    cases = {
        "ssh_bruteforce high": "rb-ssh-brute",
        "fim_tamper": "rb-fim",
        "web_scan": "rb-web-scan",
        "unknown malicious": "rb-unknown-malicious",
        "port_scan_internal": "rb-port-scan",
    }
    for query, doc_id in cases.items():
        hits = kb.search(query, top_k=1)
        assert hits and hits[0]["doc_id"] == doc_id, query


def test_vector_mode_returns_scores():
    hits = load_default().search("ssh_bruteforce high", mode="vector")
    assert hits and hits[0]["doc_id"] == "rb-ssh-brute"
    assert "score_parts" not in hits[0]


def test_hybrid_rerank_exposes_score_parts():
    hits = load_default().search("ssh_bruteforce high")
    top = hits[0]
    assert top["doc_id"] == "rb-ssh-brute"
    assert set(top["score_parts"]) == {"bm25", "vector", "exact"}
    assert top["score_parts"]["exact"] == 1.0


def test_bm25_no_match_returns_empty():
    assert load_default().search("zzzzqqqq") == []


def test_triage_retrieves_runbook_into_plan(tmp_path):
    app = build_app(
        str(tmp_path / "store.db"),
        str(tmp_path / "ckpt.db"),
    )
    try:
        result = app.service.open_case(
            "INC-RAG-1",
            "t1",
            {
                "rule": "ssh_bruteforce",
                "host": "web-01",
                "src_ip": "203.0.113.5",
                "severity_hint": "high",
                "frequency": 8,
            },
        )
        assert result.values["knowledge"][0]["doc_id"] == "rb-ssh-brute"
        assert result.values["plan"]["runbook"]["doc_id"] == "rb-ssh-brute"
        assert result.status == "interrupted"
    finally:
        app.close()
