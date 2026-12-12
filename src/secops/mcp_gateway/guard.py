"""MCP-Guard 适配器。

我们的 Agent 只依赖一个很窄的契约：
    POST {base}/api/gateway/check
    {"tool": "...", "arguments": {...}, "identity": {...}}
    -> {"allowed": true|false, "decision": "ALLOW|DENY", "reason": "..."}

MCP-Guard 当前主 API 是自带 agent 的 /api/chat；要作为裸工具网关，
需要它提供上面的 check 端点（或在它内部注册 SecOps 工具）。
适配器本身是 fail-closed：网络错误/非 200 一律拒绝。
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Any


class ToolDenied(RuntimeError):
    pass


class MCPGuardClient:
    def __init__(
        self,
        base_url: str,
        token: str | None = None,
        timeout: float = 10.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token or "dev-secops-token"
        self.timeout = timeout

    def check(
        self,
        tool: str,
        arguments: dict[str, Any],
        identity: dict[str, Any] | None = None,
        approval: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload = {
            "tool": tool,
            "arguments": arguments,
            "identity": identity or {},
            "approval": approval or {},
        }
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
            headers["X-SecOps-Token"] = self.token
        request = urllib.request.Request(
            self.base_url + "/api/gateway/check",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                result = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise ToolDenied(f"MCP-Guard HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            raise ToolDenied(f"MCP-Guard 不可用: {exc}") from exc

        if result.get("allowed") is True:
            return result
        if result.get("approval_required") and (approval or {}).get("approved") is True:
            return result
        reason = result.get("reason") or result.get("decision") or "denied"
        raise ToolDenied(f"MCP-Guard 拒绝: {reason}")


class GuardedToolRegistry:
    def __init__(self, inner, guard: MCPGuardClient) -> None:
        self._inner = inner
        self._guard = guard

    def asset_lookup(self, host):
        return self._inner.asset_lookup(host)

    def ioc_reputation(self, ip):
        return self._inner.ioc_reputation(ip)

    def execute_action(
        self,
        case_id: str,
        action: dict[str, Any],
        idem_key: str,
        approval: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        roles = [
            role.strip()
            for role in os.environ.get("SECOPS_MCP_GUARD_ROLES", "admin").split(",")
            if role.strip()
        ]
        self._guard.check(
            tool=str(action.get("kind", "unknown")),
            arguments={
                "target": action.get("target"),
                "action_id": action.get("action_id"),
                "case_id": case_id,
            },
            identity={"case_id": case_id, "roles": roles},
            approval=approval or {},
        )
        return self._inner.execute_action(case_id, action, idem_key, approval)
