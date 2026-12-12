"""ReAct 循环测试：正常终止、步数上限、重复动作、无工具、planner 异常。"""

from __future__ import annotations

from secops.agent.react import ReActLoop


def _scripted(decisions):
    """按顺序返回预置决策的 planner（确定性，不依赖模型）。"""
    queue = list(decisions)

    def planner(_payload):
        if queue:
            return queue.pop(0)
        return {"final": "done"}

    return planner


def test_final_stops_immediately():
    loop = ReActLoop(tools={}, planner=_scripted([{"final": "ok"}]))
    result = loop.run({"q": "x"})
    assert result.stop_reason == "final"
    assert result.answer == "ok"
    assert result.steps == []


def test_tool_then_final_records_observation():
    tools = {"asset_lookup": lambda args: {"host": args["host"], "criticality": "high"}}
    loop = ReActLoop(
        tools=tools,
        planner=_scripted(
            [
                {"thought": "先查资产", "action": "asset_lookup", "input": {"host": "web-01"}},
                {"final": "关键资产"},
            ]
        ),
        max_steps=5,
    )
    result = loop.run({"q": "x"})
    assert result.stop_reason == "final"
    assert len(result.steps) == 1
    assert result.steps[0].observation["criticality"] == "high"


def test_max_steps_stops_loop():
    loop = ReActLoop(
        tools={"noop": lambda args: {"ok": True}},
        planner=lambda _p: {"action": "noop", "input": {"i": 1}},
        max_steps=3,
        max_repeats=99,
    )
    result = loop.run({"q": "x"})
    assert result.stop_reason == "max_steps"
    assert len(result.steps) == 3


def test_repeated_action_detected_before_max_steps():
    loop = ReActLoop(
        tools={"noop": lambda args: {"ok": True}},
        planner=lambda _p: {"action": "noop", "input": {"same": True}},
        max_steps=10,
        max_repeats=2,
    )
    result = loop.run({"q": "x"})
    assert result.stop_reason == "repeated_action"
    assert len(result.steps) == 2


def test_missing_action_stops_as_no_tool():
    loop = ReActLoop(tools={}, planner=lambda _p: {"thought": "先想想"})
    result = loop.run({"q": "x"})
    assert result.stop_reason == "no_tool"


def test_unknown_tool_becomes_observation_not_crash():
    loop = ReActLoop(
        tools={},
        planner=_scripted(
            [{"action": "missing", "input": {}}, {"final": "改用别的方式"}]
        ),
    )
    result = loop.run({"q": "x"})
    assert result.stop_reason == "final"
    assert result.steps[0].observation == {"error": "unknown_tool:missing"}


def test_tool_exception_becomes_observation():
    def boom(_args):
        raise RuntimeError("tool down")

    loop = ReActLoop(
        tools={"boom": boom},
        planner=_scripted([{"action": "boom", "input": {}}, {"final": "降级"}],),
    )
    result = loop.run({"q": "x"})
    assert result.stop_reason == "final"
    assert "tool down" in result.steps[0].observation["error"]


def test_planner_exception_returns_planner_error():
    def broken(_payload):
        raise RuntimeError("llm down")

    loop = ReActLoop(tools={}, planner=broken)
    result = loop.run({"q": "x"})
    assert result.stop_reason == "planner_error"
    assert "llm down" in result.error
