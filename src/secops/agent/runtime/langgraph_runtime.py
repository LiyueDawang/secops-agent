"""LangGraph 适配器：把 StateGraph 的 invoke/get_state 翻译成 AgentRuntime 端口。"""

from __future__ import annotations

from typing import Any

from langgraph.types import Command

from secops.agent.runtime.port import RunResult


def _extract_interrupts(snapshot: Any, values: dict[str, Any]) -> list[dict[str, Any]]:
    """从 LangGraph 快照里取 interrupt payload。

    兼容两种来源：task.interrupts（新版本标准位置）与 state 里的
    `__interrupt__` 键（旧版本/兼容路径）；取到的是 Interrupt 包装对象，
    用 getattr(item, "value", item) 还原成原始 dict。
    """
    out: list[dict[str, Any]] = []
    for task in getattr(snapshot, "tasks", ()) or ():
        for item in getattr(task, "interrupts", ()) or ():
            out.append(getattr(item, "value", item))
    if not out:
        raw = values.get("__interrupt__")
        if raw:
            out = [getattr(item, "value", item) for item in raw]
    return out


class LangGraphRuntime:
    """只做三件事：start / resume / snapshot。业务语义一律不在这里。

    thread_id 即 case_id；config 只带 thread_id，checkpointer 负责持久化。
    """

    def __init__(self, graph: Any) -> None:
        self._graph = graph

    def _config(self, thread_id: str) -> dict[str, Any]:
        """LangGraph 的线程配置：checkpoint 按 thread_id 隔离。"""
        return {"configurable": {"thread_id": thread_id}}

    def start(self, thread_id: str, payload: dict[str, Any]) -> RunResult:
        """从初始 state 跑图；返回快照（可能 interrupted）。"""
        self._graph.invoke(payload, self._config(thread_id))
        return self.snapshot(thread_id)

    def stream(self, thread_id: str, payload: dict[str, Any]):
        """按 updates 模式流式跑图：每个节点产出 {node: update} 块。"""
        yield from self._graph.stream(
            payload, self._config(thread_id), stream_mode="updates"
        )

    def resume(self, thread_id: str, value: Any) -> RunResult:
        """从 interrupt 恢复；已完结线程直接返回终态（不重放副作用）。

        判断依据是 state.next 为空：为空说明没有待执行节点，
        再 invoke(Command(resume=...)) 只会重复结算，因此提前返回。
        """
        state = self._graph.get_state(self._config(thread_id))
        if not state.next:
            # 已经跑完的线程再 resume：不重放，直接返回终态
            return RunResult(
                thread_id=thread_id,
                status="completed",
                values=dict(state.values or {}),
            )
        self._graph.invoke(Command(resume=value), self._config(thread_id))
        return self.snapshot(thread_id)

    def snapshot(self, thread_id: str) -> RunResult:
        """读快照：status 由 state.next 是否为空决定。"""
        state = self._graph.get_state(self._config(thread_id))
        values = dict(state.values or {})
        interrupts = _extract_interrupts(state, values)
        return RunResult(
            thread_id=thread_id,
            status="interrupted" if state.next else "completed",
            values=values,
            interrupts=interrupts,
            next_nodes=list(state.next or ()),
        )
