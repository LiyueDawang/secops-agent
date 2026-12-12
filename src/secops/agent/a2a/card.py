"""默认 AgentCard：声明本项目可被委托的三个能力。

安全域的三件事：分诊、调查、处置提案。卡是静态 JSON（可导出给调用方），
不含租户数据；真实网络暴露/鉴权不在核心子集内（见 D7 边界）。
"""

from __future__ import annotations

from .models import AgentCard, AgentSkill

TRIAGE_ALERT = AgentSkill(
    skill_id="triage.alert",
    name="告警分诊",
    description="对一条安全告警做归一化、分类与严重度判断",
    input_schema={
        "type": "object",
        "required": ["rule", "host"],
        "properties": {
            "rule": {"type": "string"},
            "host": {"type": "string"},
            "src_ip": {"type": ["string", "null"]},
            "severity_hint": {"type": ["string", "null"]},
        },
    },
    output_schema={
        "type": "object",
        "required": ["severity", "is_true_positive"],
        "properties": {
            "severity": {"enum": ["low", "medium", "high", "critical"]},
            "is_true_positive": {"type": "boolean"},
            "confidence": {"type": "number"},
        },
    },
)

INVESTIGATE_CASE = AgentSkill(
    skill_id="investigate.case",
    name="案件调查",
    description="基于资产与情报做有限步调查，产出证据工件",
    input_schema={
        "type": "object",
        "required": ["rule", "host"],
        "properties": {"rule": {"type": "string"}, "host": {"type": "string"}},
    },
    output_schema={
        "type": "object",
        "required": ["conclusion", "evidence"],
        "properties": {
            "conclusion": {"type": "string"},
            "evidence": {"type": "array"},
        },
    },
)

CONTAIN_PROPOSE = AgentSkill(
    skill_id="contain.propose",
    name="处置提案",
    description="给出封禁/隔离建议（执行仍需审批与令牌）",
    input_schema={
        "type": "object",
        "required": ["target", "action"],
        "properties": {"target": {"type": "string"}, "action": {"type": "string"}},
    },
    output_schema={
        "type": "object",
        "required": ["action", "risk"],
        "properties": {"action": {"type": "string"}, "risk": {"type": "string"}},
    },
)


def default_card() -> AgentCard:
    return AgentCard(
        name="secops-agent",
        version="0.1.0",
        description="可恢复、可审计的安全运营 Agent（分诊/调查/处置提案）",
        skills=[TRIAGE_ALERT, INVESTIGATE_CASE, CONTAIN_PROPOSE],
    )
