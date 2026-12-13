"""A2A 核心子集的数据模型（D7=B 边界内的四件之一：Agent Card / Message / Artifact / Task）。

刻意只实现核心子集（不做完整协议）：
- AgentCard：能力声明 + 输入/输出 schema + 版本；
- Message/Artifact：结构化 part，可校验；
- Task：`submitted → working → completed/failed` 状态机，可查询、可恢复；
- 显式 handoff 契约（见 handoff.py）。
不做：服务发现、流式传输、鉴权、多 Agent 互操作、真实网络协议、完整错误码。

状态机规则：终态（completed/failed）不可再变；重复 complete/fail 是幂等 no-op。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

SUBMITTED = "submitted"
WORKING = "working"
INPUT_REQUIRED = "input-required"
COMPLETED = "completed"
FAILED = "failed"
CANCELLED = "cancelled"

TERMINAL_STATES = {COMPLETED, FAILED, CANCELLED}
PART_TYPES = {"text", "data"}


class A2AError(ValueError):
    """协议层错误（非法 part、非法状态迁移、未知 skill）。"""


@dataclass
class MessagePart:
    """消息/工件的一段内容：text 或 data（JSON 可序列化 dict）。"""

    type: str
    text: str = ""
    data: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        if self.type not in PART_TYPES:
            raise A2AError(f"不支持的 part 类型: {self.type}")
        if self.type == "text" and not self.text:
            raise A2AError("text part 不能为空")
        if self.type == "data" and not isinstance(self.data, dict):
            raise A2AError("data part 必须是 dict")

    def to_dict(self) -> dict[str, Any]:
        if self.type == "text":
            return {"type": "text", "text": self.text}
        return {"type": "data", "data": self.data}


@dataclass
class Message:
    message_id: str
    role: str
    parts: list[MessagePart] = field(default_factory=list)
    context_id: str = ""

    def __post_init__(self) -> None:
        if self.role not in ("user", "agent"):
            raise A2AError(f"非法 role: {self.role}")
        if not self.parts:
            raise A2AError("message 至少需要一个 part")

    def to_dict(self) -> dict[str, Any]:
        return {
            "message_id": self.message_id,
            "role": self.role,
            "context_id": self.context_id,
            "parts": [part.to_dict() for part in self.parts],
        }


@dataclass
class Artifact:
    artifact_id: str
    name: str
    parts: list[MessagePart] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.parts:
            raise A2AError("artifact 至少需要一个 part")

    def to_dict(self) -> dict[str, Any]:
        return {
            "artifact_id": self.artifact_id,
            "name": self.name,
            "parts": [part.to_dict() for part in self.parts],
        }


@dataclass
class AgentSkill:
    """一个可被委托的能力：id/描述/输入输出 schema。"""

    skill_id: str
    name: str
    description: str
    input_schema: dict[str, Any] = field(default_factory=dict)
    output_schema: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.skill_id,
            "name": self.name,
            "description": self.description,
            "inputSchema": self.input_schema,
            "outputSchema": self.output_schema,
        }


@dataclass
class AgentCard:
    """Agent 能力卡：版本 + 技能列表（skill_id 必须唯一）。"""

    name: str
    version: str
    description: str
    skills: list[AgentSkill] = field(default_factory=list)
    capabilities: dict[str, bool] = field(default_factory=lambda: {"streaming": False})

    def __post_init__(self) -> None:
        ids = [skill.skill_id for skill in self.skills]
        if len(ids) != len(set(ids)):
            raise A2AError(f"skill_id 重复: {ids}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": self.version,
            "description": self.description,
            "capabilities": dict(self.capabilities),
            "skills": [skill.to_dict() for skill in self.skills],
        }


@dataclass
class Task:
    """一次委托：状态机 + 消息与工件；终态不可逆、重复操作幂等。"""

    task_id: str
    context_id: str
    skill_id: str
    state: str = SUBMITTED
    messages: list[Message] = field(default_factory=list)
    artifacts: list[Artifact] = field(default_factory=list)
    error: str = ""

    def start(self) -> None:
        if self.state != SUBMITTED:
            return
        self.state = WORKING

    def need_input(self) -> None:
        """进入 input-required：等待人工审批/补充信息（对应图里的 interrupt）。"""
        if self.state in TERMINAL_STATES or self.state == INPUT_REQUIRED:
            return
        if self.state != WORKING:
            raise A2AError(f"非法状态迁移: {self.state} → {INPUT_REQUIRED}")
        self.state = INPUT_REQUIRED

    def resume_work(self) -> None:
        """人工结论回来后恢复为 working（再由执行器推进到终态）。"""
        if self.state == INPUT_REQUIRED:
            self.state = WORKING

    def complete(self, artifacts: list[Artifact] | None = None) -> None:
        if self.state in TERMINAL_STATES:
            return  # 幂等：重复完成不改变终态
        if self.state != WORKING:
            raise A2AError(f"非法状态迁移: {self.state} → {COMPLETED}")
        self.artifacts.extend(artifacts or [])
        self.state = COMPLETED

    def fail(self, error: str) -> None:
        if self.state in TERMINAL_STATES:
            return
        self.error = error
        self.state = FAILED

    def cancel(self) -> None:
        """取消：submitted/working/input-required 都可以直接取消；终态幂等。"""
        if self.state in TERMINAL_STATES:
            return
        self.state = CANCELLED

    @property
    def terminal(self) -> bool:
        return self.state in TERMINAL_STATES

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "context_id": self.context_id,
            "skill_id": self.skill_id,
            "state": self.state,
            "error": self.error,
            "messages": [message.to_dict() for message in self.messages],
            "artifacts": [artifact.to_dict() for artifact in self.artifacts],
        }
