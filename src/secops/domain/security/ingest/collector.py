"""采集器：把 Wazuh 告警增量写进 JSONL。

两种来源：
    file     Wazuh manager 本机的 /var/ossec/logs/alerts/alerts.json（推荐，零依赖）
    indexer  Wazuh indexer 的 _search（跨机采集时用）

增量与去重：
    file 模式记文件字节偏移，文件轮转/截断时自动从头读；
    indexer 模式按 timestamp 过滤 + 告警 id 去重。
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import ssl
import urllib.request
from pathlib import Path
from typing import Any, Iterable, Iterator

from secops.domain.security.ingest.wazuh import normalize


# -- 状态 -----------------------------------------------------------------
def load_state(path: str | Path) -> dict[str, Any]:
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_state(path: str | Path, state: dict[str, Any]) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(state, handle, ensure_ascii=False)
    os.replace(tmp, path)


# -- 来源 -----------------------------------------------------------------
def iter_alerts_file(path: str | Path) -> Iterator[dict[str, Any]]:
    """一次性读完 alerts.json（小文件/调试用；增量请用 collect_file）。"""
    with open(path, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def fetch_indexer(
    url: str,
    user: str,
    password: str,
    index: str = "wazuh-alerts-*",
    since: str | None = None,
    limit: int = 500,
    insecure: bool = False,
    timeout: float = 30.0,
) -> Iterator[dict[str, Any]]:
    """分页拉取 indexer 里的告警（_source）。"""
    context = ssl._create_unverified_context() if insecure else None
    token = base64.b64encode(f"{user}:{password}".encode("utf-8")).decode("ascii")
    endpoint = f"{url.rstrip('/')}/{index}/_search"
    offset = 0

    while True:
        query: dict[str, Any] = {"bool": {"must": []}}
        if since:
            query["bool"]["must"].append({"range": {"timestamp": {"gt": since}}})
        body = {
            "size": limit,
            "from": offset,
            "sort": [{"timestamp": {"order": "asc"}}],
            "query": query,
        }
        request = urllib.request.Request(
            endpoint,
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Basic {token}",
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=timeout, context=context) as response:
            payload = json.loads(response.read().decode("utf-8"))

        hits = payload.get("hits", {}).get("hits", [])
        if not hits:
            return
        for hit in hits:
            source = hit.get("_source")
            if isinstance(source, dict):
                yield source
        if len(hits) < limit:
            return
        offset += limit


# -- 采集 -----------------------------------------------------------------
def _alert_key(raw: dict[str, Any]) -> str:
    existing = raw.get("id")
    if existing:
        return str(existing)
    return hashlib.sha1(
        json.dumps(raw, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _write(out_handle, raw_handle, raw: dict[str, Any]) -> bool:
    normalized = normalize(raw)
    if normalized is None:
        return False
    out_handle.write(json.dumps(normalized, ensure_ascii=False) + "\n")
    raw_handle.write(json.dumps(raw, ensure_ascii=False) + "\n")
    return True


def collect_file(
    input_path: str | Path,
    out_path: str | Path,
    raw_out_path: str | Path,
    state_path: str | Path,
) -> dict[str, Any]:
    """按字节偏移增量读取 manager 的 alerts.json。"""
    state = load_state(state_path)
    offset = int(state.get("file_offset", 0))
    size = os.path.getsize(input_path)
    stats = {"source": "file", "read": 0, "written": 0, "skipped": 0, "rotated": False}

    if offset > size:  # 文件被轮转或截断
        offset = 0
        stats["rotated"] = True

    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(raw_out_path).parent.mkdir(parents=True, exist_ok=True)

    with open(input_path, "rb") as source:
        source.seek(offset)
        with open(out_path, "a", encoding="utf-8") as out_handle, open(
            raw_out_path, "a", encoding="utf-8"
        ) as raw_handle:
            while True:
                line = source.readline()
                if not line:
                    break
                if not line.endswith(b"\n"):  # 半行：留到下次
                    break
                offset += len(line)
                stats["read"] += 1
                try:
                    raw = json.loads(line.decode("utf-8", errors="replace"))
                except json.JSONDecodeError:
                    stats["skipped"] += 1
                    continue
                if _write(out_handle, raw_handle, raw):
                    stats["written"] += 1
                else:
                    stats["skipped"] += 1

    state["file_offset"] = offset
    save_state(state_path, state)
    stats["offset"] = offset
    return stats


def collect_stream(
    raw_alerts: Iterable[dict[str, Any]],
    out_path: str | Path,
    raw_out_path: str | Path,
    state_path: str | Path,
    seen_limit: int = 5000,
) -> dict[str, Any]:
    """通用增量采集（indexer 模式）：按告警 id 去重。"""
    state = load_state(state_path)
    seen = set(state.get("seen", []))
    stats = {"read": 0, "written": 0, "duplicates": 0, "skipped": 0}

    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(raw_out_path).parent.mkdir(parents=True, exist_ok=True)

    with open(out_path, "a", encoding="utf-8") as out_handle, open(
        raw_out_path, "a", encoding="utf-8"
    ) as raw_handle:
        for raw in raw_alerts:
            stats["read"] += 1
            key = _alert_key(raw)
            if key in seen:
                stats["duplicates"] += 1
                continue
            if _write(out_handle, raw_handle, raw):
                stats["written"] += 1
                seen.add(key)
                state["last_ts"] = (normalize(raw) or {}).get("ts") or state.get("last_ts")
            else:
                stats["skipped"] += 1

    state["seen"] = list(seen)[-seen_limit:]
    save_state(state_path, state)
    return stats
