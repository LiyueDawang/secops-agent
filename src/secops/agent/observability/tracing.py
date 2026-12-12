"""运行轨迹：把每个节点的耗时/输入输出摘要落库，供排障与演示。"""

from __future__ import annotations

import json
import os
import time
from typing import Any, Callable

from secops.platform.models import utcnow
from secops.agent.observability.observability import record_step

NodeFn = Callable[[dict[str, Any]], dict[str, Any]]


class TokenBudgetExceeded(RuntimeError):
    """单次运行 token 超过预算。"""


def _summary(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, default=str)[:4000]
    except (TypeError, ValueError):
        return str(value)[:4000]


class TraceRecorder:
    def __init__(self, store) -> None:
        self._store = store
        # 仅用于演示/压测：每个节点前人为延迟，方便观察流式输出与取消
        self._delay = max(0.0, float(os.environ.get("SECOPS_NODE_DELAY_MS", "0")) / 1000)
        self._budget = max(0, int(os.environ.get("SECOPS_TOKEN_BUDGET", "0") or 0))

    def wrap_node(self, node: str, fn: NodeFn) -> NodeFn:
        def wrapper(state: dict[str, Any]) -> dict[str, Any]:
            run_id = str(state.get("case_id") or "unknown")
            tenant_id = str(state.get("tenant_id") or "unknown")
            self._store.start_run(run_id, tenant_id, run_id)
            if self._delay:
                time.sleep(self._delay)
            started_at = utcnow()
            started = time.perf_counter()
            try:
                if self._budget:
                    run = self._store.get_run(run_id)
                    used = int((run or {}).get("total_tokens") or 0)
                    if used >= self._budget:
                        raise TokenBudgetExceeded(
                            f"token 预算 {self._budget} 已用尽（已用 {used}）"
                        )
                result = fn(state)
            except BaseException as exc:  # noqa: BLE001 - 要记录后原样抛出
                duration = int((time.perf_counter() - started) * 1000)
                interrupted = "interrupt" in type(exc).__name__.lower()
                if isinstance(exc, TokenBudgetExceeded):
                    status = "budget_exceeded"
                elif interrupted:
                    status = "interrupted"
                else:
                    status = "error"
                self._store.add_run_step(
                    run_id,
                    node,
                    status,
                    started_at,
                    duration,
                    summary=_summary(
                        {
                            "state": "waiting"
                            if interrupted
                            else "budget"
                            if isinstance(exc, TokenBudgetExceeded)
                            else "failed"
                        }
                    ),
                    error=None if interrupted else str(exc),
                )
                record_step(
                    node,
                    run_id,
                    tenant_id,
                    status,
                    duration,
                    error=None if interrupted else str(exc),
                )
                raise
            duration = int((time.perf_counter() - started) * 1000)
            usage = result.get("usage") if isinstance(result, dict) else None
            if not usage and isinstance(result, dict):
                classification = result.get("classification")
                if isinstance(classification, dict):
                    usage = classification.get("usage")
            prompt_tokens = int((usage or {}).get("prompt_tokens") or 0)
            completion_tokens = int((usage or {}).get("completion_tokens") or 0)
            total_tokens = int(
                (usage or {}).get("total_tokens") or prompt_tokens + completion_tokens
            )
            cost_usd = float((usage or {}).get("cost_usd") or 0.0)
            self._store.add_run_step(
                run_id,
                node,
                "ok",
                started_at,
                duration,
                summary=_summary(result),
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                cost_usd=cost_usd,
            )
            record_step(
                node,
                run_id,
                tenant_id,
                "ok",
                duration,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                cost_usd=cost_usd,
            )
            return result

        return wrapper

    def mark(self, run_id: str, status: str) -> None:
        self._store.mark_run(run_id, status)

    def finish(self, run_id: str, status: str, error: str | None = None) -> None:
        self._store.finish_run(run_id, status, error)
