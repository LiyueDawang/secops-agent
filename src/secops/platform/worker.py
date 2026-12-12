"""案件 worker：从 Postgres/SQLite 队列领取任务并跑分诊图。

    python -m secops.platform.worker --once
    python -m secops.platform.worker --interval 2

多进程安全：claim 用条件 update，只有一个 worker 能拿到同一 job；
案件执行还有 Postgres advisory lock 兜底。

边界：worker 崩溃后 job 会停在 running（没有 lease/超时回收），
需要人工重入队或后续加 lease；--once 用于测试/演练。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import uuid
from typing import Any

from secops.app import build_app


def process_once(app, worker_id: str = "worker") -> dict[str, Any] | None:
    """领一个 job 并跑完；成功/失败都回写队列状态，异常不外抛。

    返回 None 表示队列为空（--once 时打印 empty 后退出）。
    """
    job = app.store.claim_case_job(worker_id)
    if job is None:
        return None
    try:
        result = app.service.open_case(
            job["case_id"],
            job["tenant_id"],
            json.loads(job["alert"]),
        )
        app.store.finish_case_job(job["job_id"], "done")
        return {
            "job_id": job["job_id"],
            "case_id": job["case_id"],
            "status": "done",
            "run_status": result.status,
        }
    except Exception as exc:  # noqa: BLE001 - 失败要落库
        app.store.finish_case_job(job["job_id"], "error", str(exc))
        return {
            "job_id": job["job_id"],
            "case_id": job["case_id"],
            "status": "error",
            "error": str(exc),
        }


def main(argv: list[str] | None = None) -> int:
    """CLI 入口：--once 跑一个 job 退出；否则按 interval 轮询。"""
    parser = argparse.ArgumentParser(description="SecOps 案件队列 worker")
    parser.add_argument(
        "--database",
        default=os.environ.get("SECOPS_DATABASE_URL", "data/api-store.db"),
    )
    parser.add_argument(
        "--checkpoint",
        default=os.environ.get("SECOPS_CHECKPOINT", "data/api-checkpoints.db"),
    )
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=float, default=2.0)
    parser.add_argument("--worker-id", default=f"worker-{uuid.uuid4().hex[:6]}")
    args = parser.parse_args(argv)

    app = build_app(args.database, args.checkpoint)
    try:
        while True:
            result = process_once(app, args.worker_id)
            if result is not None:
                print(json.dumps(result, ensure_ascii=False), flush=True)
            elif args.once:
                print(json.dumps({"status": "empty"}, ensure_ascii=False))
            if args.once:
                return 0
            # 下限 0.2s：避免空队列时空转打满 CPU
            time.sleep(max(0.2, args.interval))
    finally:
        app.close()


if __name__ == "__main__":
    sys.exit(main())

