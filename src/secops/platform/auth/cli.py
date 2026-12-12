"""用户管理 CLI。

    python -m secops.platform.auth.cli create-user --username admin --role admin --tenant t1
    python -m secops.platform.auth.cli create-user --username alice --role analyst --tenant t1 --password 'Passw0rd!'
    python -m secops.platform.auth.cli list-users --tenant t1
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from typing import Sequence

from secops.platform.store import Store
from secops.platform.auth.deps import ROLES
from secops.platform.auth.passwords import hash_password


def _public(user: dict) -> dict:
    return {
        "username": user["username"],
        "tenant_id": user["tenant_id"],
        "role": user["role"],
        "active": bool(user["active"]),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SecOps 用户管理")
    parser.add_argument(
        "--database",
        default=os.environ.get("SECOPS_DATABASE_URL") or "data/api-store.db",
        help="SQLite 路径或数据库 URL",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    create = sub.add_parser("create-user")
    create.add_argument("--username", required=True)
    create.add_argument("--tenant", default="tenant-demo")
    create.add_argument("--role", default="viewer", choices=sorted(ROLES))
    create.add_argument("--password", default="")

    listing = sub.add_parser("list-users")
    listing.add_argument("--tenant", default=None)

    args = parser.parse_args(argv)
    store = Store(args.database)
    try:
        if args.command == "create-user":
            password = args.password or getpass.getpass("密码: ")
            if len(password) < 8:
                print("密码至少 8 位", file=sys.stderr)
                return 2
            user = store.create_user(
                args.username,
                args.tenant,
                hash_password(password),
                args.role,
            )
            print(json.dumps(_public(user), ensure_ascii=False))
            return 0

        users = [_public(user) for user in store.list_users(args.tenant)]
        print(json.dumps(users, ensure_ascii=False, indent=2))
        return 0
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        store.close()


if __name__ == "__main__":
    sys.exit(main())

