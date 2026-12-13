"""分诊服务：业务代码只依赖 AgentRuntime 端口，不认识 LangGraph。"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterator

from secops.platform.audit import AuditChain
from secops.agent.guardrails.cancellation import CancelRegistry, RunCancelled
from secops.agent.routing import route_alert, routing_enabled
from secops.platform.models import CaseStatus, utcnow
from secops.agent.runtime.port import AgentRuntime, RunResult
from secops.platform.store import Store
from secops.agent.observability.tracing import TokenBudgetExceeded


class TriageService:
    def __init__(
        self,
        runtime: AgentRuntime,
        store: Store,
        auditor: AuditChain,
        tracer=None,
        cancels: CancelRegistry | None = None,
    ) -> None:
        self._runtime = runtime
        self._store = store
        self._auditor = auditor
        self._tracer = tracer
        self._cancels = cancels or CancelRegistry()

    @staticmethod
    def _payload(case_id: str, tenant_id: str, alert: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "case_id": case_id,
            "tenant_id": tenant_id,
            "alert": alert,
            "tools": [],
        }
        # 路由只作建议写进 state；默认开启，SECOPS_ROUTING=0 可关
        if routing_enabled():
            payload["routing"] = route_alert(alert).to_dict()
        return payload

    def _mark_cancelled(self, case_id: str, reason: str) -> None:
        self._store.set_status(case_id, CaseStatus.CANCELLED.value)
        self._auditor.append(
            case_id,
            "case_cancelled",
            {"reason": reason},
            idem_key=f"cancel:{case_id}",
        )
        if self._tracer is not None:
            self._tracer.finish(case_id, "cancelled")

    def open_case(
        self, case_id: str, tenant_id: str, alert: dict[str, Any]
    ) -> RunResult:
        with self._store.case_lock(case_id):
            return self._open_case_locked(case_id, tenant_id, alert)

    def _open_case_locked(
        self, case_id: str, tenant_id: str, alert: dict[str, Any]
    ) -> RunResult:
        if self._store.get_case(case_id) is not None:
            raise ValueError(f"case {case_id} 已存在，请换一个 case_id 或先 reset")
        self._store.upsert_case(case_id, tenant_id, alert, status="new")
        self._cancels.begin(case_id)
        try:
            result = self._runtime.start(
                case_id, self._payload(case_id, tenant_id, alert)
            )
        except RunCancelled:
            self._mark_cancelled(case_id, "用户取消")
            raise
        except TokenBudgetExceeded as exc:
            if self._tracer is not None:
                self._tracer.finish(case_id, "budget_exceeded", str(exc))
            raise
        except Exception as exc:
            if self._tracer is not None:
                self._tracer.finish(case_id, "error", str(exc))
            raise
        finally:
            self._cancels.end(case_id)

        if result.status == "interrupted":
            self._store.set_status(case_id, CaseStatus.AWAITING_APPROVAL.value)
            if self._tracer is not None:
                self._tracer.mark(case_id, "waiting_approval")
        elif self._tracer is not None:
            self._tracer.finish(case_id, str(result.values.get("status") or "completed"))
        return result

    @staticmethod
    def _chunk_event(chunk: dict[str, Any]) -> dict[str, Any]:
        for node, update in chunk.items():
            if node == "__interrupt__":
                return {"type": "interrupt"}
            output: dict[str, Any] = {}
            if isinstance(update, dict):
                for key in (
                    "status",
                    "plan",
                    "classification",
                    "action_result",
                    "approval",
                    "tools",
                ):
                    if key in update:
                        output[key] = update[key]
            return {"type": "node", "node": node, "output": output}
        return {"type": "node", "node": "unknown", "output": {}}

    def open_case_stream(
        self, case_id: str, tenant_id: str, alert: dict[str, Any]
    ) -> Iterator[dict[str, Any]]:
        with self._store.case_lock(case_id):
            yield from self._open_case_stream_locked(case_id, tenant_id, alert)

    def _open_case_stream_locked(
        self, case_id: str, tenant_id: str, alert: dict[str, Any]
    ) -> Iterator[dict[str, Any]]:
        """启动一次运行，并把节点事件逐个 yield 给 SSE。"""
        if self._store.get_case(case_id) is not None:
            raise ValueError(f"case {case_id} 已存在，请换一个 case_id 或先 reset")
        self._store.upsert_case(case_id, tenant_id, alert, status="new")
        self._cancels.begin(case_id)
        try:
            for chunk in self._runtime.stream(
                case_id, self._payload(case_id, tenant_id, alert)
            ):
                yield self._chunk_event(chunk)

            snapshot = self._runtime.snapshot(case_id)
            if snapshot.status == "interrupted":
                self._store.set_status(case_id, CaseStatus.AWAITING_APPROVAL.value)
                if self._tracer is not None:
                    self._tracer.mark(case_id, "waiting_approval")
                yield {
                    "type": "interrupted",
                    "case_status": CaseStatus.AWAITING_APPROVAL.value,
                    "pending_approval": snapshot.pending_approval,
                }
            else:
                status = str(snapshot.values.get("status") or "completed")
                if self._tracer is not None:
                    self._tracer.finish(case_id, status)
                yield {"type": "completed", "case_status": status}
        except RunCancelled:
            self._mark_cancelled(case_id, "用户取消")
            yield {"type": "cancelled", "case_status": CaseStatus.CANCELLED.value}
        except TokenBudgetExceeded as exc:
            if self._tracer is not None:
                self._tracer.finish(case_id, "budget_exceeded", str(exc))
            yield {"type": "budget_exceeded", "error": str(exc)}
        except Exception as exc:  # noqa: BLE001
            if self._tracer is not None:
                self._tracer.finish(case_id, "error", str(exc))
            yield {"type": "error", "error": str(exc)}
        finally:
            self._cancels.end(case_id)

    def cancel(self, case_id: str) -> bool:
        return self._cancels.request(case_id)

    def cancel_task(self, case_id: str) -> bool:
        """外部（A2A/控制台）取消：运行中协作式取消；审批态直接置 cancelled。

        为什么审批态要单独处理：图停在 interrupt 时没有活动运行，
        协作式取消没有事件可置；但业务上"取消一个等审批的案件"是合法操作。
        取消后案件状态不再是 awaiting_approval，后续 decide 会被 API/A2A 的
        状态检查拒绝（不会把已取消的案件又执行掉）。
        """
        if self._cancels.request(case_id):
            return True
        case = self._store.get_case(case_id)
        if case is None or case["status"] in (
            CaseStatus.CLOSED.value,
            CaseStatus.CONTAINED.value,
            CaseStatus.REJECTED.value,
            CaseStatus.TIMEOUT.value,
            CaseStatus.CANCELLED.value,
        ):
            return False
        snapshot = self._runtime.snapshot(case_id)
        if snapshot.status != "interrupted":
            return False
        self._mark_cancelled(case_id, "A2A 取消")
        return True

    def decide(
        self,
        case_id: str,
        approved: bool | None,
        approver: str = "",
        note: str = "",
        reason: str = "",
    ) -> RunResult:
        with self._store.case_lock(case_id):
            return self._decide_locked(case_id, approved, approver, note, reason)

    def _decide_locked(
        self,
        case_id: str,
        approved: bool | None,
        approver: str = "",
        note: str = "",
        reason: str = "",
    ) -> RunResult:
        try:
            result = self._runtime.resume(
                case_id,
                {
                    "approved": approved,
                    "approver": approver,
                    "note": note,
                    "reason": reason,
                    "decided_at": utcnow(),
                },
            )
        except TokenBudgetExceeded as exc:
            if self._tracer is not None:
                self._tracer.finish(case_id, "budget_exceeded", str(exc))
            raise
        except Exception as exc:
            if self._tracer is not None:
                self._tracer.finish(case_id, "error", str(exc))
            raise
        if self._tracer is not None:
            if result.status == "completed":
                self._tracer.finish(
                    case_id, str(result.values.get("status") or "completed")
                )
            else:
                self._tracer.mark(case_id, "waiting_approval")
        return result

    def get(self, case_id: str) -> dict[str, Any] | None:
        return self._store.get_case(case_id)

    def snapshot(self, case_id: str) -> RunResult:
        return self._runtime.snapshot(case_id)

    def audit_events(self) -> list[dict[str, Any]]:
        return self._auditor.events()

    def verify_audit(self) -> tuple[bool, str | None]:
        return self._auditor.verify()

    def sweep_timeouts(
        self,
        timeout_seconds: int = 900,
        now: datetime | None = None,
        limit: int = 200,
    ) -> list[str]:
        """把等待超过阈值的审批置为 timeout。"""
        current = now or datetime.now(timezone.utc)
        expired: list[str] = []
        for case in self._store.list_cases(
            status=CaseStatus.AWAITING_APPROVAL.value, limit=limit
        ):
            updated_at = case.get("updated_at") or ""
            try:
                stamp = datetime.fromisoformat(updated_at)
            except ValueError:
                continue
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            if (current - stamp).total_seconds() < timeout_seconds:
                continue

            snapshot = self._runtime.snapshot(case["case_id"])
            if snapshot.status != "interrupted":
                continue

            self.decide(
                case["case_id"],
                approved=None,
                reason=f"审批超时（>{timeout_seconds}s）",
            )
            expired.append(case["case_id"])
        return expired
