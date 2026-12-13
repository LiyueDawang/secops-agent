"""A2A 核心子集（D7=C）：Card / Task 生命周期 / Message-Artifact / 显式 handoff + 真实 HTTP。

不做完整协议：服务发现、流式、鉴权、多 Agent 互操作、完整错误码。
"""

from .card import CONTAIN_PROPOSE, INVESTIGATE_CASE, TRIAGE_ALERT, default_card
from .client import A2AClient, A2AClientError
from .executor import A2AExecutor, A2ATaskNotFound, A2ATaskStateError
from .handoff import HandoffContract, TaskStore, should_handoff
from .models import (
    CANCELLED,
    COMPLETED,
    FAILED,
    INPUT_REQUIRED,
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
    "CANCELLED",
    "COMPLETED",
    "FAILED",
    "INPUT_REQUIRED",
    "SUBMITTED",
    "WORKING",
    "A2AError",
    "A2AClient",
    "A2AClientError",
    "A2AExecutor",
    "A2ATaskNotFound",
    "A2ATaskStateError",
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
