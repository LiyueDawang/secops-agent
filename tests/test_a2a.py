"""A2A 核心子集测试：Card/Message/Artifact/Task 生命周期/显式 handoff。"""

from __future__ import annotations

import pytest

from secops.agent.a2a import (
    COMPLETED,
    FAILED,
    A2AError,
    HandoffContract,
    TaskStore,
    default_card,
    should_handoff,
)
from secops.agent.a2a.models import Artifact, Message, MessagePart, Task


def test_agent_card_declares_unique_skills_and_schemas():
    card = default_card().to_dict()
    assert card["name"] == "secops-agent"
    assert card["version"]
    ids = [skill["id"] for skill in card["skills"]]
    assert len(ids) == len(set(ids)) == 3
    assert all("inputSchema" in skill and "outputSchema" in skill for skill in card["skills"])


def test_message_and_artifact_validate_parts():
    message = Message("m1", "user", [MessagePart("text", text="hi")])
    assert message.to_dict()["parts"][0]["text"] == "hi"
    with pytest.raises(A2AError):
        MessagePart("image")
    with pytest.raises(A2AError):
        Message("m2", "user", [])
    with pytest.raises(A2AError):
        Artifact("a1", "empty", [])


def test_task_lifecycle_and_terminal_idempotency():
    task = Task("t1", "ctx", "investigate.case")
    assert task.state == "submitted"
    task.start()
    assert task.state == "working"
    task.complete([Artifact("a1", "result", [MessagePart("data", data={"ok": True})])])
    assert task.state == COMPLETED
    task.fail("late failure")
    assert task.state == COMPLETED  # 终态不可逆
    task.complete()  # 幂等 no-op
    assert len(task.artifacts) == 1


def test_task_fail_sets_error():
    task = Task("t2", "ctx", "x")
    task.start()
    task.fail("tool down")
    assert task.state == FAILED
    assert task.error == "tool down"


def test_task_input_required_round_trip():
    task = Task("t3", "ctx", "investigate.case")
    task.start()
    task.need_input()
    assert task.state == "input-required"
    task.resume_work()
    assert task.state == "working"
    task.complete()
    assert task.state == COMPLETED


def test_task_cancel_from_input_required_is_terminal():
    task = Task("t4", "ctx", "investigate.case")
    task.start()
    task.need_input()
    task.cancel()
    assert task.state == "cancelled"
    task.complete()
    assert task.state == "cancelled"  # 终态不可逆


def test_handoff_success_attaches_artifact():
    contract = HandoffContract()
    contract.register("investigate.case", lambda payload: {"conclusion": "ok"})
    task = contract.delegate("t1", "ctx", "investigate.case", {"alert": {}})
    assert task.state == COMPLETED
    assert task.artifacts[0].parts[0].data["conclusion"] == "ok"


def test_handoff_unknown_skill_fails():
    contract = HandoffContract()
    task = contract.delegate("t1", "ctx", "missing.skill", {})
    assert task.state == FAILED
    assert "unknown_skill" in task.error


def test_handoff_handler_exception_fails_task():
    def boom(_payload):
        raise RuntimeError("sub-agent crashed")

    contract = HandoffContract()
    contract.register("investigate.case", boom)
    task = contract.delegate("t1", "ctx", "investigate.case", {})
    assert task.state == FAILED
    assert "sub-agent crashed" in task.error


def test_handoff_is_idempotent_by_task_id():
    calls = {"n": 0}

    def handler(_payload):
        calls["n"] += 1
        return {"ok": True}

    contract = HandoffContract()
    contract.register("investigate.case", handler)
    first = contract.delegate("t1", "ctx", "investigate.case", {})
    second = contract.delegate("t1", "ctx", "investigate.case", {})
    assert calls["n"] == 1
    assert first is second
    assert second.state == COMPLETED


def test_task_store_create_is_idempotent():
    store = TaskStore()
    first = store.create("t1", "ctx", "skill")
    second = store.create("t1", "ctx", "skill")
    assert first is second


def test_should_handoff_only_for_investigate_decision():
    assert should_handoff({"decision": "investigate"}, "triage")
    assert should_handoff({"decision": "investigate"}, "investigation")
    assert not should_handoff({"decision": "auto_close"}, "triage")
    assert not should_handoff({"decision": "investigate"}, "compliance")
