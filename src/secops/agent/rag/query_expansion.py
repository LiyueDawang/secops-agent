"""Query 扩展：规则版、离线、可复现。

不调模型、不联网。做法是领域同义词/别名替换：原始 query 里命中某个
触发词时，用它的同义表达生成 1~2 个变体 query，配合多路召回做融合。

这是 RAG 里"Query 改写"最便宜的一档：确定性改写（词级），不是语义改写。
真实生产里语义改写要接 LLM（伪反馈 PRF / HyDE），接口上我们把
`expand_query(query) -> list[str]` 留成可替换的点。

默认关闭（SECOPS_QUERY_EXPANSION=1 开启），因为现有 22 条检索评测的
基线是在不扩展的情况下测的；开启后要重测 Hit@1/MRR。
"""

from __future__ import annotations

import os
import re

# 触发词 → 同义表达列表（第一个是原词本身，用于归一）。
# 词级替换：query 里出现触发词就替换成其他同义词，产生变体。
# 只放安全运营域里确定不会歧义的词，避免引入噪声。
SYNONYM_GROUPS: dict[str, list[str]] = {
    "ssh": ["ssh", "sshd", "secure shell"],
    "bruteforce": ["bruteforce", "brute force", "暴力破解", "暴破"],
    "failed logon": ["failed logon", "登录失败", "logon failure", "4625"],
    "fim": ["fim", "file integrity", "文件完整性", "文件篡改"],
    "web scan": ["web scan", "web attack", "web 扫描", "web 攻击"],
    "port scan": ["port scan", "端口扫描", "internal scan"],
    "malicious": ["malicious", "恶意", "blacklist", "黑名单"],
    "ioc": ["ioc", "indicator of compromise", "情报"],
    "audit": ["audit", "审计", "audit chain", "hash chain"],
    "evidence": ["evidence", "证据", "forensic", "取证"],
}

_MAPPING: dict[str, list[str]] = {}
for _group in SYNONYM_GROUPS.values():
    for _term in _group:
        _MAPPING.setdefault(_term.lower(), _group)

_ASCII_TERM = re.compile(r"^[a-z0-9 ]+$")


def _replace_once(query: str, term: str, synonym: str) -> str | None:
    """在 query 里替换 term 的第一个出现（大小写不敏感），未命中返回 None。

    ASCII 词用字母数字边界匹配（不是 \\b，因为 \\b 把下划线当词内字符）：
    能命中 ssh_bruteforce 里的 ssh，但不会把 sshd 里的 ssh 换成 sshdd；
    CJK 词没有边界概念，按子串匹配。
    """
    if _ASCII_TERM.match(term):
        pattern = re.compile(
            rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", re.IGNORECASE
        )
        if not pattern.search(query):
            return None
        return pattern.sub(synonym, query, count=1)
    index = query.lower().find(term)
    if index < 0:
        return None
    return query[:index] + synonym + query[index + len(term):]


def expand_query(query: str, max_queries: int = 3) -> list[str]:
    """返回 [原 query, 变体1, ...]，最多 max_queries 个。

    确定性：同一输入永远同一输出；变体按触发词出现顺序生成，
    数量到上限就停。命中不了任何触发词就只返回原 query。
    """
    if not query or max_queries < 1:
        return [query] if query else []
    lower = query.lower()
    variants = [query]
    for term, group in _MAPPING.items():
        if len(variants) >= max_queries:
            break
        if term not in lower:
            continue
        for synonym in group:
            if synonym.lower() == term:
                continue
            replaced = _replace_once(query, term, synonym)
            if replaced is None:
                continue
            variant = " ".join(replaced.split())
            if variant.lower() == lower:
                continue
            if any(existing.lower() == variant.lower() for existing in variants):
                continue
            variants.append(variant)
            if len(variants) >= max_queries:
                break
    return variants


def expand_enabled() -> bool:
    return os.environ.get("SECOPS_QUERY_EXPANSION", "0") == "1"
