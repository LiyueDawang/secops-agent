"""LangGraph 适配器：把 StateGraph 的 invoke/get_state 翻译成 AgentRuntime 端口。"""

from __future__ import annotations

from typing import Any

from langgraph.types import Command

from .port import RunResult


def _extract_interrupts(snapshot: Any, values: dict[str, Any]) -> list[dict[str, Any]]:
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
    """只做三件事：start / resume / snapshot。业务语义一律不在这里。"""

    def __init__(self, graph: Any) -> None:
        self._graph = graph

    def _config(self, thread_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": thread_id}}

    def start(self, thread_id: str, payload: dict[str, Any]) -> RunResult:
        self._graph.invoke(payload, self._config(thread_id))
        return self.snapshot(thread_id)

    def stream(self, thread_id: str, payload: dict[str, Any]):
        yield from self._graph.stream(
            payload, self._config(thread_id), stream_mode="updates"
        )

    def resume(self, thread_id: str, value: Any) -> RunResult:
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
