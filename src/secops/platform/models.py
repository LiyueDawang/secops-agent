"""领域模型里最薄的那一层：状态、时间、Case 视图。

刻意不用 ORM：P1 的实体只有 Case / 动作台账 / 审计事件三个，
SQL 直接写出来比引一层 ORM 更容易看清事务边界。
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class CaseStatus(str, Enum):
    NEW = "new"                      # 刚接入
    TRIAGED = "triaged"              # 已分类
    AWAITING_APPROVAL = "awaiting_approval"
    CONTAINED = "contained"          # 处置已执行
    CLOSED = "closed"                # 自动关闭 / 调查后关闭
    REJECTED = "rejected"            # 审批被拒
    TIMEOUT = "timeout"              # 审批超时
    CANCELLED = "cancelled"          # 运行被用户取消


# 只有这些状态下才允许产生副作用；finalize 写库前会再校验一次
TERMINAL = {
    CaseStatus.CLOSED,
    CaseStatus.REJECTED,
    CaseStatus.TIMEOUT,
    CaseStatus.CANCELLED,
}


def case_view(case: dict[str, Any] | None) -> dict[str, Any] | None:
    """给 CLI / API 用的稳定字段集，避免把内部字段直接漏出去。"""
    if case is None:
        return None
    return {
        "case_id": case["case_id"],
        "tenant_id": case["tenant_id"],
        "status": case["status"],
        "severity": case["severity"],
        "updated_at": case["updated_at"],
        "alert": case["alert"],
    }
