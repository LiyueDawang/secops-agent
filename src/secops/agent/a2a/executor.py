"""A2A 执行器：把 HTTP task 映射到现有分诊运行时（不另起执行引擎）。

硬约束（ADR-0015）：
- `task_id = case_id`，1:1 映射；不建第二张任务表；
- task 状态从 cases.status + runtime 快照派生，单点写入，避免双状态源；
- 执行复用 `TriageService.open_case / decide / cancel_task`，checkpointer 仍是唯一状态源；
- 本模块不 import domain（service/store 由装配根注入，鸭子类型）。

状态映射：
    cases: closed/contained              → completed
    cases: rejected/timeout              → failed（error 记原因）
    cases: cancelled                     → cancelled
    runtime 停在 interrupt / awaiting    → input-required（等待审批）
    其它（new/running）                  → working
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .models import Artifact, MessagePart


class A2ATaskNotFound(LookupError):
    """task(=case) 不存在或跨租户。"""


class A2ATaskStateError(RuntimeError):
    """当前状态不允许该操作（如对非 input-required 任务 resume）。"""


@dataclass
class A2AExecutor:
    """task 生命周期执行器；service 需提供 open_case/decide/snapshot/cancel_task。"""

    service: Any
    store: Any

    # -- 查询 -------------------------------------------------------------
    def _view(self, task_id: str, tenant_id: str) -> dict[str, Any]:
        case = self.store.get_case(task_id, tenant_id=tenant_id)
        if case is None:
            raise A2ATaskNotFound(f"task 不存在: {task_id}")
        snapshot = self.service.snapshot(task_id)
        state = self._state_of(case["status"], snapshot.status)
        artifacts = self._artifacts(task_id, snapshot.values or {})
        payload: dict[str, Any] = {
            "task_id": task_id,
            "context_id": case["tenant_id"],
            "state": state,
            "case_status": case["status"],
            "artifacts": artifacts,
        }
        if state == "input-required":
            payload["input"] = snapshot.pending_approval
        if state == "failed":
            approval = snapshot.values.get("approval") or {}
            payload["error"] = (
                approval.get("reason") or approval.get("note") or case["status"]
            )
        return payload

    @staticmethod
    def _state_of(case_status: str, run_status: str) -> str:
        if case_status in ("closed", "contained"):
            return "completed"
        if case_status == "cancelled":
            return "cancelled"
        if case_status in ("rejected", "timeout"):
            return "failed"
        if run_status == "interrupted" or case_status == "awaiting_approval":
            return "input-required"
        return "working"

    @staticmethod
    def _artifacts(task_id: str, values: dict[str, Any]) -> list[dict[str, Any]]:
        """把 plan/动作结果收敛成 A2A artifact（data part），没有内容则返回空。"""
        plan = values.get("plan") or {}
        data = {
            "case_status": values.get("status"),
            "action_result": values.get("action_result"),
            "investigation": plan.get("investigation"),
            "runbook": plan.get("runbook"),
        }
        if all(value is None for value in data.values()):
            return []
        artifact = Artifact(
            artifact_id=f"{task_id}-result",
            name="triage-result",
            parts=[MessagePart("data", data=data)],
        )
        return [artifact.to_dict()]

    # -- 写操作 -----------------------------------------------------------
    def create_task(
        self, task_id: str, tenant_id: str, alert: dict[str, Any]
    ) -> dict[str, Any]:
        """建 task；task_id 已存在则幂等返回现有视图（不重跑）。"""
        existing = self.store.get_case(task_id, tenant_id=tenant_id)
        if existing is not None:
            return self._view(task_id, tenant_id)
        self.service.open_case(task_id, tenant_id, alert)
        return self._view(task_id, tenant_id)

    def get_task(self, task_id: str, tenant_id: str) -> dict[str, Any]:
        return self._view(task_id, tenant_id)

    def resume(
        self,
        task_id: str,
        tenant_id: str,
        approved: bool,
        approver: str,
        note: str = "",
    ) -> dict[str, Any]:
        """只有在等待审批（input-required）时允许 resume；否则 409。"""
        view = self._view(task_id, tenant_id)
        if view["state"] != "input-required":
            raise A2ATaskStateError(
                f"task {task_id} 状态是 {view['state']}，不在 input-required"
            )
        self.service.decide(
            task_id, approved, approver=approver or "a2a-client", note=note
        )
        return self._view(task_id, tenant_id)

    def cancel(self, task_id: str, tenant_id: str) -> dict[str, Any]:
        """取消：终态幂等返回；运行中/审批态交给 service.cancel_task。"""
        view = self._view(task_id, tenant_id)
        if view["state"] in ("completed", "failed", "cancelled"):
            return view
        if not self.service.cancel_task(task_id):
            raise A2ATaskStateError(f"task {task_id} 当前不可取消")
        return self._view(task_id, tenant_id)
