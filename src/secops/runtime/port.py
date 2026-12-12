"""AgentRuntime 端口。

业务代码只依赖这个协议，不依赖 LangGraph。
换 Pydantic AI / 自研状态机 / Temporal 时，只换适配器。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterator, Literal, Protocol

RunStatus = Literal["completed", "interrupted"]


@dataclass
class RunResult:
    thread_id: str
    status: RunStatus
    values: dict[str, Any]
    interrupts: list[dict[str, Any]] = field(default_factory=list)
    next_nodes: list[str] = field(default_factory=list)

    @property
    def pending_approval(self) -> dict[str, Any] | None:
        for item in self.interrupts:
            if isinstance(item, dict) and item.get("type") == "approval_request":
                return item
        return None


class AgentRuntime(Protocol):
    def start(self, thread_id: str, payload: dict[str, Any]) -> RunResult: ...

    def stream(
        self, thread_id: str, payload: dict[str, Any]
    ) -> Iterator[dict[str, Any]]: ...

    def resume(self, thread_id: str, value: Any) -> RunResult: ...

    def snapshot(self, thread_id: str) -> RunResult: ...
