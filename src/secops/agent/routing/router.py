"""意图路由：把"这条告警该走哪条处理路径"从分诊逻辑里独立出来。

为什么单独一层：
- 路由是"分诊之前"的决定（走标准分诊 / 合规流程 / 调查子图），
  混在 classify/decide 里会让主链越来越难测；
- 规则优先、LLM 可选：确定性规则覆盖已知规则类型，未知/模糊时才让模型判；
- 低置信度一律兜底到 triage（宁可多走主链，也不把案件丢到没人处理的路径）。

边界：路由只做"建议"，不写案件状态、不执行副作用；调用方（service/ingest）
决定是否采纳。真实 LLM 判型通过注入 `llm_router` 实现，本模块不绑死模型。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Callable

# 可用路由：triage（标准九节点）、compliance（SCA 合规）、investigation（调查子图）
ROUTES = ("triage", "compliance", "investigation")


@dataclass(frozen=True)
class IntentRule:
    """关键词规则：命中任一关键词即得分，score 高者胜。"""

    name: str
    intent: str
    route: str
    keywords: tuple[str, ...]
    score: float = 0.8


DEFAULT_RULES: tuple[IntentRule, ...] = (
    IntentRule(
        "ssh_bruteforce",
        "incident_ssh",
        "triage",
        ("ssh_bruteforce", "bruteforce", "暴破", "暴力破解", "5763"),
        0.9,
    ),
    IntentRule(
        "failed_logon",
        "incident_logon",
        "triage",
        ("failed_logon", "登录失败", "4625", "logon"),
        0.85,
    ),
    IntentRule(
        "fim_tamper",
        "incident_fim",
        "triage",
        ("fim_tamper", "fim", "文件完整性", "篡改"),
        0.85,
    ),
    IntentRule(
        "web_scan",
        "incident_web",
        "triage",
        ("web_scan", "web", "扫描", "注入", "遍历"),
        0.8,
    ),
    IntentRule(
        "suspicious_login",
        "incident_login",
        "triage",
        ("suspicious_login", "异常登录", "可疑登录"),
        0.85,
    ),
    IntentRule(
        "compliance_finding",
        "compliance",
        "compliance",
        ("compliance", "sca", "等保", "cis", "合规"),
        0.9,
    ),
)


@dataclass
class RoutingDecision:
    """路由结论：intent 是语义类别，route 是处理路径，confidence 供调用方决策。"""

    intent: str
    route: str
    confidence: float
    reason: str
    rule: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "intent": self.intent,
            "route": self.route,
            "confidence": round(self.confidence, 3),
            "reason": self.reason,
            "rule": self.rule,
        }


def _alert_text(alert: dict[str, Any]) -> str:
    """拼出用于匹配的文本：规则名 + 描述 + 严重度提示。"""
    return " ".join(
        str(alert.get(key) or "") for key in ("rule", "description", "severity_hint")
    ).lower()


def route_alert(
    alert: dict[str, Any],
    rules: tuple[IntentRule, ...] | None = None,
    llm_router: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    min_confidence: float = 0.6,
) -> RoutingDecision:
    """先规则匹配，命中则返回；否则可选 LLM 判型；都没有就兜底 triage。

    llm_router 返回 {"intent","route","confidence","reason"}；route 非法或
    confidence < min_confidence 时回退到规则/兜底（fail-safe）。
    """
    text = _alert_text(alert)
    best: IntentRule | None = None
    for rule in rules or DEFAULT_RULES:
        if any(keyword.lower() in text for keyword in rule.keywords):
            if best is None or rule.score > best.score:
                best = rule
    if best is not None:
        return RoutingDecision(
            intent=best.intent,
            route=best.route,
            confidence=best.score,
            reason=f"命中规则 {best.name}（关键词匹配）",
            rule=best.name,
        )

    if llm_router is not None:
        try:
            result = llm_router(alert)
        except Exception as exc:  # noqa: BLE001 - 路由失败必须兜底，不能中断案件
            return RoutingDecision(
                intent="unknown",
                route="triage",
                confidence=0.2,
                reason=f"LLM 路由失败，兜底 triage：{exc}",
            )
        route = str(result.get("route") or "")
        confidence = float(result.get("confidence") or 0.0)
        if route in ROUTES and confidence >= min_confidence:
            return RoutingDecision(
                intent=str(result.get("intent") or "unknown"),
                route=route,
                confidence=confidence,
                reason=str(result.get("reason") or "LLM 判型"),
            )
        return RoutingDecision(
            intent="unknown",
            route="triage",
            confidence=0.2,
            reason=f"LLM 低置信度({confidence:.2f})或非法路由({route})，兜底 triage",
        )

    return RoutingDecision(
        intent="unknown",
        route="triage",
        confidence=0.2,
        reason="无规则命中且未配置 LLM 路由，兜底 triage",
    )


def routing_enabled() -> bool:
    """默认开启；SECOPS_ROUTING=0 可整体关闭（回退到 triage）。"""
    return os.environ.get("SECOPS_ROUTING", "1") != "0"
