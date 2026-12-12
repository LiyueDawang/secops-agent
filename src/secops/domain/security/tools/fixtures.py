"""工具夹具：资产、情报、动作效果。

MCP server 和本地 ToolRegistry 共用这一份，避免两边数据漂移。
"""

from __future__ import annotations

from typing import Any

ASSETS: dict[str, dict[str, Any]] = {
    "web-01": {"host": "web-01", "owner": "电商业务", "criticality": "high", "env": "prod"},
    "db-01": {"host": "db-01", "owner": "数据平台", "criticality": "critical", "env": "prod"},
    "pc-07": {"host": "pc-07", "owner": "财务部", "criticality": "low", "env": "office"},
}

IOC: dict[str, dict[str, Any]] = {
    "203.0.113.5": {
        "reputation": "malicious",
        "tags": ["c2", "brute-force"],
        "source": "spike-fixture",
    },
    "198.51.100.23": {
        "reputation": "suspicious",
        "tags": ["scanner"],
        "source": "spike-fixture",
    },
}

EFFECTS: dict[str, str] = {
    "isolate_host": "主机已移入隔离 VLAN（仿真，生产走 Wazuh active response）",
    "block_ip": "边界防火墙已封禁该 IP（仿真）",
    "disable_account": "账号已禁用（仿真）",
}


def effect_for(kind: str) -> str:
    return EFFECTS.get(kind, "已执行（仿真）")


def asset(host: str | None) -> dict[str, Any]:
    if not host:
        return {"host": None, "criticality": "unknown", "owner": "未登记"}
    return dict(ASSETS.get(host, {"host": host, "criticality": "unknown", "owner": "未登记"}))


def reputation(ip: str | None) -> dict[str, Any]:
    if not ip:
        return {"reputation": "unknown", "tags": [], "source": "n/a"}
    if ip.startswith(("10.", "172.16.", "192.168.")):
        return {"reputation": "internal", "tags": [], "source": "rfc1918"}
    return dict(IOC.get(ip, {"reputation": "unknown", "tags": [], "source": "n/a"}))
