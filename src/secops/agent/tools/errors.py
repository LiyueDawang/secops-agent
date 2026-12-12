"""工具失败分类与重试矩阵。

面试常问"工具调用失败怎么办"，关键是**分类型处理**，不能一律重试：
- 参数错（invalid_args）：重试也不会对，直接失败并让调用方修参数；
- 权限拒绝（denied）：重试等于刷权限，直接失败；
- 超时/网络（timeout/network）：可重试一次，但**不得绕过幂等台账**；
- 未知（unknown）：保守不重试，记录原样错误。

写工具的重试必须经过 `execute_with_ledger`：先占台账再执行，
重试前检查台账；这样"网络超时→重试"不会产生第二次副作用。
"""

from __future__ import annotations

import socket
import time
import urllib.error
from typing import Any, Callable

INVALID_ARGS = "invalid_args"
TIMEOUT = "timeout"
DENIED = "denied"
NETWORK = "network"
UNKNOWN = "unknown"

RETRYABLE = {TIMEOUT, NETWORK}
MAX_RETRIES = {TIMEOUT: 1, NETWORK: 1, INVALID_ARGS: 0, DENIED: 0, UNKNOWN: 0}


def classify_error(exc: BaseException) -> str:
    """异常 → 失败类型；顺序敏感（先判具体类型再落到 unknown）。"""
    from secops.agent.tools.guard import ToolDenied

    if isinstance(exc, ToolDenied) or isinstance(exc, PermissionError):
        return DENIED
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return TIMEOUT
    if isinstance(exc, (urllib.error.URLError, ConnectionError, OSError)) and not isinstance(
        exc, TimeoutError
    ):
        return NETWORK
    if isinstance(exc, (ValueError, TypeError, KeyError, AssertionError)):
        return INVALID_ARGS
    message = str(exc).lower()
    if "timeout" in message or "timed out" in message:
        return TIMEOUT
    if "permission" in message or "denied" in message or "forbidden" in message:
        return DENIED
    if "connection" in message or "network" in message or "unreachable" in message:
        return NETWORK
    return UNKNOWN


def retry_budget(kind: str) -> int:
    """该类型允许的重试次数（0 表示不重试）。"""
    return MAX_RETRIES.get(kind, 0)


def call_with_retry(
    fn: Callable[[], Any],
    classify: Callable[[BaseException], str] = classify_error,
    backoff_seconds: float = 0.0,
    max_retries: int | None = None,
) -> dict[str, Any]:
    """执行一次可重试调用；返回 {ok, result|error_kind, attempts}。

    只对 timeout/network 重试（默认各 1 次）；其它错误原样返回类型，
    由调用方决定降级（参数错→让模型重规划，权限拒绝→升级给人）。
    """
    attempts = 0
    last_kind = UNKNOWN
    last_error: BaseException | None = None
    while True:
        attempts += 1
        try:
            return {"ok": True, "result": fn(), "attempts": attempts}
        except BaseException as exc:  # noqa: BLE001 - 分类后统一返回
            last_kind = classify(exc)
            last_error = exc
            budget = retry_budget(last_kind) if max_retries is None else max_retries
            if attempts > budget:
                return {
                    "ok": False,
                    "error_kind": last_kind,
                    "error": str(last_error),
                    "attempts": attempts,
                }
            if backoff_seconds:
                time.sleep(backoff_seconds)


def execute_with_ledger(
    store,
    idem_key: str,
    case_id: str,
    action: dict[str, Any],
    execute: Callable[[], dict[str, Any]],
    backoff_seconds: float = 0.0,
) -> dict[str, Any]:
    """写工具的安全执行：台账占位 → 可重试执行 → 回填结果。

    重试发生在"占位之后、回填之前"：即便第一次实际已生效但响应超时，
    重试也只会再次调用同一个幂等工具（server 侧按 idem_key 去重），
    不会产生第二次副作用。占位失败（重复）直接返回 duplicate。
    """
    if not store.reserve_action(idem_key, case_id, action):
        return {
            "executed": False,
            "duplicate": True,
            "idem_key": idem_key,
            "note": "该动作此前已执行过，本次跳过",
        }
    outcome = call_with_retry(execute, backoff_seconds=backoff_seconds)
    if outcome["ok"]:
        result = outcome["result"]
    else:
        result = {
            "executed": False,
            "failed": True,
            "error_kind": outcome["error_kind"],
            "error": outcome["error"],
            "attempts": outcome["attempts"],
            "idem_key": idem_key,
        }
    store.finish_action(idem_key, result)
    return result
