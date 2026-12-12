"""哈希链审计。

每条事件都带 prev_hash，篡改任何一条的 payload / 删除中间一条都会在 verify() 时断链。
P1 用 SHA-256 是为了零依赖；生产口径与 audit-chain 项目一致：SM3 + 外部锚点。
注意：**尾部截断**单靠链本身发现不了（删掉最后 N 条，链仍然自洽），
所以生产必须配合外部锚点/定期签名，这一点在 ADR 里写明了。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from .models import utcnow

GENESIS = "0" * 64


def _canon(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class AuditChain:
    def __init__(self, store) -> None:
        self._store = store

    def append(
        self,
        case_id: str,
        event_type: str,
        payload: dict[str, Any],
        idem_key: str | None = None,
    ) -> dict[str, Any]:
        """追加一条事件；带 idem_key 时天然幂等（节点重放不会写第二条）。"""
        with self._store.lock:
            if idem_key:
                existing = self._store.find_audit_by_idem(idem_key)
                if existing is not None:
                    return self._row_to_event(existing)

            last = self._store.last_audit()
            seq = int(last["seq"]) + 1 if last else 1
            prev_hash = last["hash"] if last else GENESIS
            created_at = utcnow()
            body = {
                "seq": seq,
                "case_id": case_id,
                "event_type": event_type,
                "payload": payload,
                "prev_hash": prev_hash,
                "ts": created_at,
            }
            digest = hashlib.sha256(_canon(body).encode("utf-8")).hexdigest()
            self._store.insert_audit(
                seq=seq,
                case_id=case_id,
                event_type=event_type,
                payload=_canon(payload),
                prev_hash=prev_hash,
                digest=digest,
                idem_key=idem_key,
                created_at=created_at,
            )
            return {**body, "hash": digest}

    def verify(self) -> tuple[bool, str | None]:
        prev_hash = GENESIS
        for row in self._store.audit_rows():
            if row["prev_hash"] != prev_hash:
                return False, f"seq={row['seq']} prev_hash 断链"
            body = {
                "seq": row["seq"],
                "case_id": row["case_id"],
                "event_type": row["event_type"],
                "payload": json.loads(row["payload"]),
                "prev_hash": row["prev_hash"],
                "ts": row["created_at"],
            }
            digest = hashlib.sha256(_canon(body).encode("utf-8")).hexdigest()
            if digest != row["hash"]:
                return False, f"seq={row['seq']} 内容被篡改"
            prev_hash = row["hash"]
        return True, None

    def events(self) -> list[dict[str, Any]]:
        return [self._row_to_event(r) for r in self._store.audit_rows()]

    @staticmethod
    def _row_to_event(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "seq": row["seq"],
            "case_id": row["case_id"],
            "event_type": row["event_type"],
            "payload": json.loads(row["payload"]),
            "prev_hash": row["prev_hash"],
            "ts": row["created_at"],
            "hash": row["hash"],
        }
