"""分诊图装配。

图是固定的八步，分叉只在两处：
    decide   → 高危走 approval，其余直接 finalize
    approval → 批了走 execute，拒了/超时直接 finalize
"""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from ...audit import AuditChain
from ...tooling import ToolRegistry
from .classifier import Classifier
from .nodes import build_nodes
from .state import TriageState


def route_after_decide(state: TriageState) -> str:
    return "approval" if state["plan"]["decision"] == "request_approval" else "finalize"


def route_after_approval(state: TriageState) -> str:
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
):
    nodes = build_nodes(
        store=store,
        auditor=auditor,
        tools=tools,
        classifier=classifier,
        knowledge=knowledge,
        memory=memory,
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
