"""本地工具注册表（进程内实现）。

接口与 MCPToolRegistry 一致；生产用 SECOPS_TOOL_TRANSPORT=mcp 切到 MCP。
本地实现不校验审批令牌——审批已由图的 execute 节点把关，这里保持测试简单。
"""

from __future__ import annotations

from typing import Any

from secops.domain.security.tools.fixtures import asset, effect_for, reputation


class ToolRegistry:
    def __init__(self, store) -> None:
        self._store = store

    def asset_lookup(self, host: str | None) -> dict[str, Any]:
        return asset(host)

    def ioc_reputation(self, ip: str | None) -> dict[str, Any]:
        return reputation(ip)

    def execute_action(
        self,
        case_id: str,
        action: dict[str, Any],
        idem_key: str,
        approval: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """执行（仿真）副作用；幂等由 action_ledger 的主键保证。"""
        if not self._store.reserve_action(idem_key, case_id, action):
            return {
                "executed": False,
                "duplicate": True,
                "idem_key": idem_key,
                "note": "该动作此前已执行过，本次跳过",
            }

        kind = action["kind"]
        result = {
            "executed": True,
            "duplicate": False,
            "idem_key": idem_key,
            "tool": kind,
            "target": action.get("target"),
            "effect": effect_for(kind),
        }
        self._store.finish_action(idem_key, result)
        return result
