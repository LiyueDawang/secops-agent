"""调查子图：取证 → 结论，供主流程显式 handoff 调用。

为什么是子图而不是再加两个主图节点：
- 调查是"可选分支"（只有 investigate 决策才需要），塞进主图会让主链更重；
- 子图有自己的状态契约（InvestigationState），可独立测试/替换；
- 内部用 ReAct 组件做有限步取证（asset → ioc → 结论），
  这是 ReAct 在真实链路里的第一次接入，而不是玩具 demo。

边界：默认不接主图（SECOPS_INVESTIGATION=1 才启用），避免改变主链评测基线。
"""

from __future__ import annotations

from typing import Any, Callable, TypedDict

from langgraph.graph import END, START, StateGraph

from secops.agent.react import ReActLoop


class InvestigationState(TypedDict, total=False):
    """调查子图状态：告警输入 + 证据列表 + 结论。"""

    alert: dict[str, Any]
    evidence: list[dict[str, Any]]
    conclusion: str
    risk: str
    status: str


def _planner(payload: dict[str, Any]) -> dict[str, Any]:
    """确定性取证计划：先资产、再情报、最后收束（测试可复现）。"""
    steps = payload.get("steps") or []
    alert = (payload.get("task") or {}).get("alert") or {}
    if not steps:
        return {
            "thought": "先确认资产重要度",
            "action": "asset_lookup",
            "input": {"host": alert.get("host") or ""},
        }
    if len(steps) == 1:
        return {
            "thought": "再查源 IP 情报",
            "action": "ioc_reputation",
            "input": {"ip": alert.get("src_ip") or ""},
        }
    return {"final": "取证完成"}


def build_investigation_graph(tools):
    """装配两节点子图：gather（ReAct 取证）→ conclude（规则结论）。"""

    def gather(state: InvestigationState) -> dict[str, Any]:
        alert = state["alert"]
        loop = ReActLoop(
            tools={
                "asset_lookup": lambda args: tools.asset_lookup(args.get("host")),
                "ioc_reputation": lambda args: tools.ioc_reputation(args.get("ip")),
            },
            planner=_planner,
            max_steps=4,
            max_repeats=2,
        )
        result = loop.run({"alert": alert})
        evidence = [
            {
                "step": index,
                "action": step.action,
                "observation": step.observation,
            }
            for index, step in enumerate(result.steps)
        ]
        return {"evidence": evidence, "status": result.stop_reason}

    def conclude(state: InvestigationState) -> dict[str, Any]:
        evidence = state.get("evidence") or []
        criticality = "unknown"
        reputation = "unknown"
        for item in evidence:
            observation = item.get("observation") or {}
            if isinstance(observation, dict):
                if "criticality" in observation:
                    criticality = str(observation["criticality"])
                if "reputation" in observation:
                    reputation = str(observation["reputation"])
        high = criticality in ("high", "critical") or reputation == "malicious"
        return {
            "conclusion": (
                f"资产重要度={criticality}，IP 信誉={reputation}；"
                + ("建议升级调查/取证" if high else "未发现高危信号，可按常规跟进")
            ),
            "risk": "high" if high else "low",
            "status": "completed",
        }

    graph = StateGraph(InvestigationState)
    graph.add_node("gather", gather)
    graph.add_node("conclude", conclude)
    graph.add_edge(START, "gather")
    graph.add_edge("gather", "conclude")
    graph.add_edge("conclude", END)
    return graph.compile()


def run_investigation(tools, alert: dict[str, Any]) -> dict[str, Any]:
    """跑一次调查，返回可序列化结果（给 handoff artifact / plan 用）。"""
    graph = build_investigation_graph(tools)
    result = graph.invoke({"alert": alert})
    return {
        "status": result.get("status", "completed"),
        "risk": result.get("risk", "unknown"),
        "conclusion": result.get("conclusion", ""),
        "evidence": result.get("evidence", []),
    }


def make_investigation_handler(tools) -> Callable[[dict[str, Any]], dict[str, Any]]:
    """A2A handoff handler：payload = {"alert": alert}。"""

    def handler(payload: dict[str, Any]) -> dict[str, Any]:
        alert = payload.get("alert") or {}
        return run_investigation(tools, alert)

    return handler
