"""分诊图的状态定义。"""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict


class TriageState(TypedDict, total=False):
    # 输入
    case_id: str
    tenant_id: str
    alert: dict[str, Any]
    # 意图路由结论（intent/route/confidence/reason），只作建议，不改决策分支
    routing: dict[str, Any]

    # 中间结果
    asset: dict[str, Any]
    intel: dict[str, Any]
    classification: dict[str, Any]
    plan: dict[str, Any]
    knowledge: list[dict[str, Any]]
    # remember 节点产物：相似历史案件摘要（只读证据，不参与决策分支）
    case_memory: list[dict[str, Any]]

    # 人工审批与执行
    approval: dict[str, Any]
    action_result: dict[str, Any]

    # 工具调用序列（节点追加，不覆盖）
    tools: Annotated[list[str], operator.add]

    # 终态
    status: str
