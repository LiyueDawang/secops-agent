"""Wazuh 告警归一化。

Wazuh 的告警字段又多又飘：rule.groups 因规则而异，Windows 事件在 data.win.* 下，
src_ip 有时在 data.srcip、有时只能从 full_log 里抠。
这一层的职责是把它压成我们自己的 alert schema，**压不了的就标 unknown，不猜**。

输出 schema（与 demo.py 的 fixture 一致，多带了溯源字段）：
    rule            ssh_bruteforce | fim_tamper | web_scan | port_scan_internal |
                    failed_logon | unknown
    host            资产名（agent.name，实验室里命名为 web-01/db-01/pc-07）
    src_ip          源 IP，可能为 None
    severity_hint   low | medium | high | critical（由 rule.level 0–15 分段）
    ts              原始时间戳
    count           触发次数（rule.firedtimes），用于“几次算爆破”这类判断
    description     规则描述
    wazuh           溯源信息：alert id / rule id / level / groups / location
"""

from __future__ import annotations

import re
from typing import Any

_IPV4 = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b")
_FROM_IP = re.compile(r"from\s+(\d{1,3}(?:\.\d{1,3}){3})")

# rule.level 0–15 → 四档。分段是经验值，必须用真实标注校准（见 lab/README）。
_LEVEL_BANDS = ((13, "critical"), (10, "high"), (6, "medium"), (0, "low"))

# 没有 group 可用时的兜底映射（只放确定度高的）
_RULE_ID_MAP = {
    "5710": "ssh_bruteforce",   # sshd: 多次认证失败
    "5712": "ssh_bruteforce",   # sshd: 暴力破解
    "5763": "ssh_bruteforce",
    "5760": "ssh_auth_failure",  # sshd: 单次认证失败
    "550": "fim_tamper",        # syscheck: 文件被修改
    "553": "fim_tamper",
    "554": "fim_tamper",
    "40112": "suspicious_login",  # 多次失败后成功
}

_WEB_GROUPS = {"web", "accesslog", "attack", "appsec"}


def severity_from_level(level: int) -> str:
    for floor, name in _LEVEL_BANDS:
        if level >= floor:
            return name
    return "low"


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _win_event_id(raw: dict[str, Any]) -> str:
    win = ((raw.get("data") or {}).get("win") or {})
    system = win.get("system") or {}
    return str(system.get("eventID") or system.get("eventId") or "")


def _win_eventdata(raw: dict[str, Any]) -> dict[str, Any]:
    win = ((raw.get("data") or {}).get("win") or {})
    return win.get("eventdata") or {}


def map_rule(raw: dict[str, Any]) -> str:
    rule_block = raw.get("rule") or {}
    groups = {str(group).lower() for group in (rule_block.get("groups") or [])}
    rule_id = str(rule_block.get("id") or "")

    # 合规扫描结果：不是安全事件，走合规工作流（P3），不要当告警处置
    if "sca" in groups:
        return "compliance_finding"
    if _win_event_id(raw) == "4625":
        return "failed_logon"
    if "syscheck" in groups:
        return "fim_tamper"
    # “多次失败后成功”是高价值信号：可能是已经打进去了
    if "attacks" in groups:
        return "suspicious_login"
    if "authentication_failures" in groups:
        return "ssh_bruteforce" if "sshd" in groups else "failed_logon"
    if "authentication_failed" in groups:
        # 单次失败：sshd 的是噪音，PAM 的归到 failed_logon
        return "ssh_auth_failure" if "sshd" in groups else "failed_logon"
    if "authentication_success" in groups or "pam" in groups:
        return "login_success"
    if "web" in groups and groups & _WEB_GROUPS:
        return "web_scan"
    if "scan" in groups:
        return "port_scan_internal"
    return _RULE_ID_MAP.get(rule_id, "unknown")


def extract_src_ip(raw: dict[str, Any]) -> str | None:
    data = raw.get("data") or {}

    for key in ("srcip", "src_ip", "src_ip_address"):
        value = data.get(key)
        if value:
            return str(value)

    eventdata = _win_eventdata(raw)
    for key in ("ipAddress", "IpAddress", "sourceIp"):
        value = eventdata.get(key)
        if value and value not in ("-", "::1", "127.0.0.1"):
            return str(value)

    full_log = str(raw.get("full_log") or "")
    match = _FROM_IP.search(full_log) or _IPV4.search(full_log)
    if match:
        return match.group(1)
    return None


def extract_host(raw: dict[str, Any]) -> str | None:
    agent = raw.get("agent") or {}
    return (
        agent.get("name")
        or agent.get("ip")
        or (raw.get("manager") or {}).get("name")
    )


def normalize(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Wazuh 原始告警（或 indexer 的 _source）→ 我们的 alert schema。"""
    if not isinstance(raw, dict):
        return None
    if "_source" in raw and isinstance(raw["_source"], dict):
        raw = raw["_source"]

    rule_block = raw.get("rule") or {}
    level = _as_int(rule_block.get("level"))
    host = extract_host(raw)
    ts = raw.get("timestamp") or raw.get("@timestamp") or ""

    if not host and not ts:
        return None

    rule = map_rule(raw)
    sca_detail = None
    if rule == "compliance_finding":
        sca = (raw.get("data") or {}).get("sca") or {}
        check = sca.get("check") or {}
        sca_detail = {
            "scan_id": sca.get("scan_id"),
            "policy": sca.get("policy"),
            "check_id": check.get("id") or str(rule_block.get("id") or ""),
            "title": check.get("title") or str(rule_block.get("description") or ""),
            # Wazuh 4.14 把 result 放在 check 里，少数版本放外层，两个都取
            "result": sca.get("result") or check.get("result") or "unknown",
            "compliance": check.get("compliance") or {},
            "remediation": check.get("remediation") or "",
        }

    payload = {
        "rule": rule,
        "host": host,
        "src_ip": extract_src_ip(raw),
        "severity_hint": severity_from_level(level),
        "ts": str(ts),
        "count": _as_int(rule_block.get("firedtimes")),
        # frequency 是规则聚合阈值（例如“8 次失败算暴破”），firedtimes 只是触发次数
        "frequency": _as_int(rule_block.get("frequency")),
        "description": str(rule_block.get("description") or "")[:500],
        "wazuh": {
            "alert_id": raw.get("id"),
            "rule_id": str(rule_block.get("id") or ""),
            "level": level,
            "groups": list(rule_block.get("groups") or []),
            "location": raw.get("location"),
        },
    }
    if sca_detail is not None:
        payload["sca"] = sca_detail
    return payload
