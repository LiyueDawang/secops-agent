"""通过 MCP 调工具的注册表，接口与本地 ToolRegistry 一致。

工具执行顺序（与本地版一致，不能调换）：
审批通过 → 台账先占位（幂等）→ 签发 HMAC 令牌 → MCP 工具调用 → 回填结果。
失败也回填台账：占位后不执行或执行失败都要留证据，避免重复执行。

分层：本类只依赖 agent/tools 与 store 端口，不继承/导入 domain 层，
保证 `agent/` 不反向依赖 `domain/`（台账语义两处各自实现，逻辑简单）。
"""

from __future__ import annotations

from typing import Any

from secops.agent.tools.approval import issue_approval
from secops.agent.tools.client import MCPToolClient


class MCPToolRegistry:
    """MCP 版工具注册表：写工具必须带审批 + 令牌；读工具直接转发。"""

    def __init__(self, client: MCPToolClient, store) -> None:
        self._client = client
        self._store = store

    def asset_lookup(self, host: str | None) -> dict[str, Any]:
        """读工具：资产查询，无需审批。"""
        return self._client.call_tool("asset_lookup", {"host": host or ""})

    def ioc_reputation(self, ip: str | None) -> dict[str, Any]:
        """读工具：IOC 信誉，无需审批。"""
        return self._client.call_tool("ioc_reputation", {"ip": ip or ""})

    def execute_action(
        self,
        case_id: str,
        action: dict[str, Any],
        idem_key: str,
        approval: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """写工具：仅 block_ip；审批 + 台账 + 令牌 + 调用 + 回填，缺一不可。"""
        if not (approval or {}).get("approved") is True:
            return {"executed": False, "reason": "not_approved"}

        kind = action["kind"]
        target = action.get("target") or ""
        if kind != "block_ip":
            return {"executed": False, "reason": f"unsupported_action:{kind}"}

        # 先占位再执行：崩溃/重放不会重复封禁（at-most-once）
        if not self._store.reserve_action(idem_key, case_id, action):
            return {
                "executed": False,
                "duplicate": True,
                "idem_key": idem_key,
                "note": "该动作此前已执行过，本次跳过",
            }

        # 令牌绑定 case/tool/target：工具 server 侧会再校验一次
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
