"""分诊图装配。

图是固定的九步，分叉只在两处：
    decide   → 高危走 approval，其余直接 finalize
    approval → 批了走 execute，拒了/超时直接 finalize
所有节点读写同一个 TriageState；状态由 checkpointer 按 case_id 持久化。
"""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from secops.platform.audit import AuditChain
from secops.domain.security.tools import ToolRegistry
from secops.domain.security.workflow.classifier import Classifier
from secops.domain.security.workflow.nodes import build_nodes
from secops.domain.security.workflow.state import TriageState


def route_after_decide(state: TriageState) -> str:
    """decide 后的条件边：只有 request_approval 进人工闸门。"""
    return "approval" if state["plan"]["decision"] == "request_approval" else "finalize"


def route_after_approval(state: TriageState) -> str:
    """approval 后的条件边：approved is True 才执行；拒绝/超时/无效都直接结案。"""
    approval = state.get("approval") or {}
    return "execute" if approval.get("approved") is True else "finalize"


def build_triage_graph(
    store: Any,
    auditor: AuditChain,
    tools: ToolRegistry,
    classifier: Classifier,
    checkpointer: Any,
    tracer: Any = None,
    guard: Any = None,
    knowledge: Any = None,
    memory: Any = None,
    investigator: Any = None,
):
    """装配九节点图并 compile(checkpointer)。

    包装顺序：先 guard（取消检查）再 tracer（计时/落轨迹），所以每个
    节点开始前先检查取消标志；tracer 记录的是节点耗时与输出摘要。
    memory=None 时 remember 退化为空操作（单测可直接 build_nodes）。
    """
    nodes = build_nodes(
        store=store,
        auditor=auditor,
        tools=tools,
        classifier=classifier,
        knowledge=knowledge,
        memory=memory,
        investigator=investigator,
    )
    if guard is not None:
        nodes = {name: guard.wrap_node(name, fn) for name, fn in nodes.items()}
    if tracer is not None:
        nodes = {name: tracer.wrap_node(name, fn) for name, fn in nodes.items()}

    graph = StateGraph(TriageState)
    for name, fn in nodes.items():
        graph.add_node(name, fn)

    graph.add_edge(START, "normalize")
    graph.add_edge("normalize", "enrich")
    graph.add_edge("enrich", "classify")
    # remember 放在 classify 之后、retrieve 之前：历史先例只读注入，
    # 不改变分类结果；memory 为 None 时该节点退化为空操作，图结构不变
    graph.add_edge("classify", "remember")
    graph.add_edge("remember", "retrieve")
    graph.add_edge("retrieve", "decide")
    graph.add_conditional_edges(
        "decide",
        route_after_decide,
        {"approval": "approval", "finalize": "finalize"},
    )
    graph.add_conditional_edges(
        "approval",
        route_after_approval,
        {"execute": "execute", "finalize": "finalize"},
    )
    graph.add_edge("execute", "finalize")
    graph.add_edge("finalize", END)

    return graph.compile(checkpointer=checkpointer)
