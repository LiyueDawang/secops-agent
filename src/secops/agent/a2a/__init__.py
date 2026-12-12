"""A2A 核心子集包（D7=B）：AgentCard / Task 生命周期 / Message-Artifact / 显式 handoff。

不做完整协议：服务发现、流式传输、鉴权、真实网络协议、完整错误码。
"""

from .card import CONTAIN_PROPOSE, INVESTIGATE_CASE, TRIAGE_ALERT, default_card
from .handoff import HandoffContract, TaskStore, should_handoff
from .models import (
    COMPLETED,
    FAILED,
    SUBMITTED,
    WORKING,
    A2AError,
    AgentCard,
    AgentSkill,
    Artifact,
    Message,
    MessagePart,
    Task,
)

__all__ = [
    "COMPLETED",
    "FAILED",
    "SUBMITTED",
    "WORKING",
    "A2AError",
    "AgentCard",
    "AgentSkill",
    "Artifact",
    "CONTAIN_PROPOSE",
    "HandoffContract",
    "INVESTIGATE_CASE",
    "Message",
    "MessagePart",
    "TRIAGE_ALERT",
    "Task",
    "TaskStore",
    "default_card",
    "should_handoff",
]
