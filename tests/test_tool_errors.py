"""工具失败分类 / 重试矩阵 / 台账交互测试。"""

from __future__ import annotations

from secops.agent.tools.errors import (
    DENIED,
    INVALID_ARGS,
    NETWORK,
    TIMEOUT,
    UNKNOWN,
    call_with_retry,
    classify_error,
    execute_with_ledger,
    retry_budget,
)
from secops.agent.tools.guard import ToolDenied
from secops.platform.store import Store


def test_classify_error_types():
    assert classify_error(TimeoutError()) == TIMEOUT
    assert classify_error(ToolDenied("no")) == DENIED
    assert classify_error(PermissionError()) == DENIED
    assert classify_error(ValueError("bad args")) == INVALID_ARGS
    assert classify_error(ConnectionError("refused")) == NETWORK
    assert classify_error(RuntimeError("weird")) == UNKNOWN


def test_retry_budget_only_for_transient_errors():
    assert retry_budget(TIMEOUT) == 1
    assert retry_budget(NETWORK) == 1
    assert retry_budget(DENIED) == 0
    assert retry_budget(INVALID_ARGS) == 0


def test_call_with_retry_retries_timeout_once():
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] == 1:
            raise TimeoutError("slow")
        return {"ok": True}

    outcome = call_with_retry(flaky)
    assert outcome["ok"] is True
    assert outcome["attempts"] == 2
    assert calls["n"] == 2


def test_call_with_retry_gives_up_after_budget():
    outcome = call_with_retry(lambda: (_ for _ in ()).throw(TimeoutError("slow")))
    assert outcome["ok"] is False
    assert outcome["error_kind"] == TIMEOUT
    assert outcome["attempts"] == 2


def test_call_with_retry_does_not_retry_denied_or_invalid():
    outcome = call_with_retry(lambda: (_ for _ in ()).throw(ToolDenied("forbidden")))
    assert outcome["error_kind"] == DENIED
    assert outcome["attempts"] == 1

    outcome = call_with_retry(lambda: (_ for _ in ()).throw(ValueError("bad")))
    assert outcome["error_kind"] == INVALID_ARGS
    assert outcome["attempts"] == 1


def test_execute_with_ledger_is_idempotent(tmp_path):
    store = Store(str(tmp_path / "store.db"))
    try:
        action = {"action_id": "block_ip-1", "kind": "block_ip", "target": "1.2.3.4"}
        calls = {"n": 0}

        def execute():
            calls["n"] += 1
            return {"executed": True, "tool": "block_ip", "target": "1.2.3.4"}

        first = execute_with_ledger(store, "c1:block_ip-1", "c1", action, execute)
        assert first["executed"] is True
        assert calls["n"] == 1
        assert store.action_count("c1") == 1

        second = execute_with_ledger(store, "c1:block_ip-1", "c1", action, execute)
        assert second["duplicate"] is True
        assert calls["n"] == 1  # 幂等：没有第二次副作用
        assert store.action_count("c1") == 1
    finally:
        store.close()


def test_execute_with_ledger_retry_succeeds_without_duplicate(tmp_path):
    store = Store(str(tmp_path / "store.db"))
    try:
        action = {"action_id": "block_ip-2", "kind": "block_ip", "target": "5.6.7.8"}
        calls = {"n": 0}

        def flaky():
            calls["n"] += 1
            if calls["n"] == 1:
                raise TimeoutError("slow response")
            return {"executed": True, "tool": "block_ip"}

        result = execute_with_ledger(store, "c2:block_ip-2", "c2", action, flaky)
        assert result["executed"] is True
        assert calls["n"] == 2
        assert store.action_count("c2") == 1
        assert store.action_entries("c2")[0]["result"]["executed"] is True
    finally:
        store.close()
