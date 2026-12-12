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
    """一次运行的快照（业务层只依赖这个结构，不认识 LangGraph）。

    - status: completed（跑完）| interrupted（停在 interrupt 等人批）
    - values: 图状态（dict，JSON 原生类型）
    - interrupts: 当前挂起的 interrupt payload 列表
    - next_nodes: 快照里待执行的节点名（判断是否还停在 approval 用）
    """

    thread_id: str
    status: RunStatus
    values: dict[str, Any]
    interrupts: list[dict[str, Any]] = field(default_factory=list)
    next_nodes: list[str] = field(default_factory=list)

    @property
    def pending_approval(self) -> dict[str, Any] | None:
        """找审批中断的 payload；没有则 None（非审批类中断不在这里）。"""
        for item in self.interrupts:
            if isinstance(item, dict) and item.get("type") == "approval_request":
                return item
        return None


class AgentRuntime(Protocol):
    """运行时端口：start / stream / resume / snapshot 四个动作。

    换 LangGraph → Pydantic AI / 自研状态机 / Temporal 时，只换适配器；
    业务代码（service.py）不 import 任何具体实现。
    """

    def start(self, thread_id: str, payload: dict[str, Any]) -> RunResult: ...

    def stream(
        self, thread_id: str, payload: dict[str, Any]
    ) -> Iterator[dict[str, Any]]: ...

    def resume(self, thread_id: str, value: Any) -> RunResult: ...

    def snapshot(self, thread_id: str) -> RunResult: ...
