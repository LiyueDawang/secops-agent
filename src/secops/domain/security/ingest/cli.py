"""采集命令行。

    # manager 本机（推荐）
    python -m secops.domain.security.ingest.cli --source file \
        --input /var/ossec/logs/alerts/alerts.json \
        --out lab/dataset/alerts.jsonl \
        --raw-out lab/dataset/raw.jsonl \
        --state lab/dataset/state.json

    # 跨机拉 indexer
    python -m secops.domain.security.ingest.cli --source indexer \
        --url https://192.168.56.10:9200 --user admin --password ****** \
        --index 'wazuh-alerts-*' --insecure
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Sequence

from secops.domain.security.ingest.collector import collect_file, collect_stream, fetch_indexer, load_state


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Wazuh 告警增量采集")
    parser.add_argument("--source", choices=("file", "indexer"), default="file")
    parser.add_argument("--input", help="file 模式：alerts.json 路径")
    parser.add_argument("--url", default="https://127.0.0.1:9200")
    parser.add_argument("--user", default="admin")
    parser.add_argument("--password", default="admin")
    parser.add_argument("--index", default="wazuh-alerts-*")
    parser.add_argument("--insecure", action="store_true", help="跳过 TLS 校验（自签证书）")
    parser.add_argument("--since", help="indexer 模式起始时间（ISO8601）")
    parser.add_argument("--limit", type=int, default=500)
    parser.add_argument("--out", default="dataset/alerts.jsonl")
    parser.add_argument("--raw-out", default="dataset/raw.jsonl")
    parser.add_argument("--state", default="dataset/state.json")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.source == "file":
        if not args.input:
            parser.error("file 模式需要 --input")
        stats = collect_file(args.input, args.out, args.raw_out, args.state)
    else:
        since = args.since or load_state(args.state).get("last_ts")
        alerts = fetch_indexer(
            url=args.url,
            user=args.user,
            password=args.password,
            index=args.index,
            since=since,
            limit=args.limit,
            insecure=args.insecure,
        )
        stats = collect_stream(alerts, args.out, args.raw_out, args.state)

    print(json.dumps(stats, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())

