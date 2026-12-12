#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""P1 spike 演示：一条告警从接入到审计落链。

关键演示的是**两个进程**：
    python demo.py --case ssh              # 高危，停在人工审批，进程退出
    python demo.py --case ssh --approve    # 另一个进程从检查点恢复，处置、结案

这不是“仿真等待”，是真的进程重启后从 SQLite 检查点接着跑。

其他：
    python demo.py --case scan             # 低危，自动关单
    python demo.py --case fim --reject     # 审批拒绝
    python demo.py --cases                 # 看所有案件
    python demo.py --audit                 # 校验哈希链
    python demo.py --reset                 # 清空 data/
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from secops.app import build_app  # noqa: E402
from secops.platform.models import case_view  # noqa: E402

DATA = ROOT / "data"
STORE_DB = DATA / "store.db"
CHECKPOINT_DB = DATA / "checkpoints.db"

CASES = {
    "ssh": {
        "rule": "ssh_bruteforce",
        "host": "web-01",
        "src_ip": "203.0.113.5",
        "severity_hint": "high",
        "count": 187,
        "ts": "2026-12-06T14:01:00Z",
    },
    "scan": {
        "rule": "port_scan_internal",
        "host": "pc-07",
        "src_ip": "10.0.0.8",
        "severity_hint": "low",
        "count": 3,
        "ts": "2026-12-06T14:05:00Z",
    },
    "fim": {
        "rule": "fim_tamper",
        "host": "db-01",
        "src_ip": "198.51.100.23",
        "severity_hint": "high",
        "path": "/etc/passwd",
        "ts": "2026-12-06T14:09:00Z",
    },
}


def _dump(result) -> None:
    brief = {
        "thread": result.thread_id,
        "status": result.status,
        "next": result.next_nodes,
        "case_status": result.values.get("status"),
        "classification": result.values.get("classification"),
        "plan": result.values.get("plan"),
        "approval": result.values.get("approval"),
        "action_result": result.values.get("action_result"),
    }
    print(json.dumps(brief, ensure_ascii=False, indent=2))


def _print_cases(app) -> None:
    rows = app.store.list_cases()
    if not rows:
        print("还没有案件。先跑：python demo.py --case ssh")
        return
    print(f"{'case_id':<16}{'status':<12}{'severity':<10}updated_at")
    for case in rows:
        view = case_view(case)
        print(
            f"{view['case_id']:<16}{view['status']:<12}"
            f"{(view['severity'] or '-'):<10}{view['updated_at']}"
        )


def _print_audit(app) -> int:
    ok, error = app.auditor.verify()
    print("审计链校验：" + ("OK" if ok else f"FAIL - {error}"))
    for event in app.auditor.events():
        print(
            f"[{event['seq']}] {event['ts']} {event['case_id']} "
            f"{event['event_type']} {event['hash'][:12]}"
        )
    return 0 if ok else 1


def _reset() -> None:
    for name in (
        "store.db",
        "store.db-wal",
        "store.db-shm",
        "checkpoints.db",
        "checkpoints.db-wal",
        "checkpoints.db-shm",
    ):
        path = DATA / name
        if path.exists():
            path.unlink()
    print("已清空 data/")


def main() -> int:
    parser = argparse.ArgumentParser(description="secops-agent P1 spike")
    parser.add_argument("--case", choices=sorted(CASES), help="案件类型")
    parser.add_argument("--approve", action="store_true", help="批准处置")
    parser.add_argument("--reject", action="store_true", help="拒绝处置")
    parser.add_argument("--timeout", action="store_true", help="模拟审批超时")
    parser.add_argument("--cases", action="store_true", help="列出所有案件")
    parser.add_argument("--audit", action="store_true", help="校验审计链")
    parser.add_argument("--reset", action="store_true", help="清空 data/")
    parser.add_argument("--tenant", default="tenant-demo")
    parser.add_argument("--approver", default="demo-approver")
    args = parser.parse_args()

    if args.reset:
        _reset()
        return 0

    app = build_app(str(STORE_DB), str(CHECKPOINT_DB))
    try:
        if args.cases:
            _print_cases(app)
            return 0
        if args.audit:
            return _print_audit(app)
        if not args.case:
            parser.error("需要 --case，或使用 --cases / --audit / --reset")

        case_id = f"INC-{args.case.upper()}-001"
        existing = app.store.get_case(case_id)

        if args.approve or args.reject or args.timeout:
            if existing is None:
                print(f"没有找到 {case_id}，先跑：python demo.py --case {args.case}")
                return 1
            approved = True if args.approve else False if args.reject else None
            note = "现场确认：主机正在被爆破" if args.approve else "业务方确认是误报"
            reason = "审批超时（900s）" if args.timeout else ""
            result = app.service.decide(
                case_id,
                approved,
                approver=args.approver,
                note=note,
                reason=reason,
            )
            _dump(result)
            return 0

        if existing is not None:
            print(f"{case_id} 已存在（{existing['status']}），用 --approve/--reject 恢复，或 --reset")
            return 1

        result = app.service.open_case(case_id, args.tenant, dict(CASES[args.case]))
        _dump(result)

        if result.status == "interrupted":
            print("\n—— 已停在人工审批（进程现在就可以退出）——")
            print(json.dumps(result.pending_approval, ensure_ascii=False, indent=2))
            print(f"\n下一步：python demo.py --case {args.case} --approve")
        return 0
    finally:
        app.close()


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
