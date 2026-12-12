"""审批超时扫描 CLI。

    python -m secops.platform.api.sweep --timeout 900
    python -m secops.platform.api.sweep --timeout 0   # 立即把所有等待中的案件置超时（演练用）
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Sequence

from secops.app import build_app


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="把等待过久的审批置为 timeout")
    parser.add_argument(
        "--store",
        default=os.environ.get("SECOPS_DATABASE_URL") or "data/api-store.db",
        help="SQLite 路径或数据库 URL",
    )
    parser.add_argument("--checkpoints", default="data/api-checkpoints.db")
    parser.add_argument("--timeout", type=int, default=900, help="秒")
    args = parser.parse_args(argv)

    app = build_app(args.store, args.checkpoints)
    try:
        expired = app.service.sweep_timeouts(args.timeout)
    finally:
        app.close()

    print(json.dumps({"expired": expired, "count": len(expired)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())

