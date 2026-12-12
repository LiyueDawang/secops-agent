"""MCP 工具 server：通过 stdio 暴露三个工具。

高危工具 `block_ip` 必须带审批令牌，令牌由审批通过后签发。
这个 server 就是未来 MCP-Guard 后面的“工具进程”。
"""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from secops.domain.security.tools.fixtures import asset, effect_for, reputation
from secops.agent.tools.approval import verify_approval

server = MCPServer("secops-tools", version="0.3.0")


@server.tool()
def asset_lookup(host: str) -> dict:
    """查资产归属与重要度。"""
    return asset(host)


@server.tool()
def ioc_reputation(ip: str) -> dict:
    """查 IP 情报信誉。"""
    return reputation(ip)


@server.tool()
def block_ip(
    ip: str, case_id: str, idem_key: str, approval_token: str
) -> dict:
    """封禁源 IP。必须带审批令牌，且令牌绑定 case / 工具 / 目标。"""
    ok, reason = verify_approval(approval_token, case_id, "block_ip", ip)
    if not ok:
        raise ValueError(f"审批令牌无效：{reason}")
    return {
        "executed": True,
        "duplicate": False,
        "idem_key": idem_key,
        "tool": "block_ip",
        "target": ip,
        "effect": effect_for("block_ip"),
    }


def main() -> None:
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
