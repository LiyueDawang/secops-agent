"""通过 MCP 调工具的注册表，接口与本地 ToolRegistry 一致。"""

from __future__ import annotations

from typing import Any

from ..tooling.builtin import ToolRegistry
from .approval import issue_approval
from .client import MCPToolClient


class MCPToolRegistry(ToolRegistry):
    def __init__(self, client: MCPToolClient, store) -> None:
        super().__init__(store)  # 复用台账/幂等逻辑
        self._client = client

    def asset_lookup(self, host: str | None) -> dict[str, Any]:
        return self._client.call_tool("asset_lookup", {"host": host or ""})

    def ioc_reputation(self, ip: str | None) -> dict[str, Any]:
        return self._client.call_tool("ioc_reputation", {"ip": ip or ""})

    def execute_action(
        self,
        case_id: str,
        action: dict[str, Any],
        idem_key: str,
        approval: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not (approval or {}).get("approved") is True:
            return {"executed": False, "reason": "not_approved"}

        kind = action["kind"]
        target = action.get("target") or ""
        if kind != "block_ip":
            return {"executed": False, "reason": f"unsupported_action:{kind}"}

        if not self._store.reserve_action(idem_key, case_id, action):
            return {
                "executed": False,
                "duplicate": True,
                "idem_key": idem_key,
                "note": "该动作此前已执行过，本次跳过",
            }

        token = issue_approval(case_id, kind, target)
        try:
            result = self._client.call_tool(
                "block_ip",
                {
                    "ip": target,
                    "case_id": case_id,
                    "idem_key": idem_key,
                    "approval_token": token,
                },
            )
        except Exception as exc:  # noqa: BLE001 - 失败也要落台账，避免重复
            result = {
                "executed": False,
                "failed": True,
                "idem_key": idem_key,
                "error": str(exc),
            }

        self._store.finish_action(idem_key, result)
        return result
