"""通用 ReAct 循环：thought → action → observation，直到终止条件。

设计要点（面试常问"Agent 怎么避免死循环"）：
- `max_steps` 硬上限，到点返回 `max_steps`，不无限重试；
- **重复动作检测**：同一 (action, input) 出现超过 max_repeats 次即终止，
  这是比"步数上限"更早、更准确的死循环信号；
- 终止原因显式返回（final / max_steps / repeated_action / no_tool /
  planner_error），调用方可以据此降级、告警或转人工；
- planner 与 tools 都注入：测试用确定性 planner，生产接 LLM 判型；
- 未知工具不抛异常（转成 observation），让模型有机会改选工具。
"""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping


@dataclass
class ReActStep:
    """一步：模型想了什么、调了哪个工具、看到了什么。"""

    thought: str
    action: str
    action_input: dict[str, Any]
    observation: Any


@dataclass
class ReActResult:
    """循环结果：answer 只在 final 时有值；stop_reason 说明为什么停。"""

    answer: Any = None
    steps: list[ReActStep] = field(default_factory=list)
    stop_reason: str = "max_steps"
    error: str | None = None


def _action_key(action: str, action_input: dict[str, Any]) -> str:
    """把 (action, input) 规范化成可比较的 key（dict 顺序不影响）。"""
    return action + ":" + json.dumps(action_input, ensure_ascii=False, sort_keys=True)


class ReActLoop:
    def __init__(
        self,
        tools: Mapping[str, Callable[[dict[str, Any]], Any]],
        planner: Callable[[dict[str, Any]], dict[str, Any]],
        max_steps: int = 8,
        max_repeats: int = 2,
    ) -> None:
        self.tools = dict(tools)
        self.planner = planner
        self.max_steps = max(1, max_steps)
        self.max_repeats = max(1, max_repeats)

    def run(self, task: dict[str, Any]) -> ReActResult:
        """执行循环。planner 返回 {"thought","action","input"} 或 {"final": ...}。"""
        steps: list[ReActStep] = []
        repeats: Counter[str] = Counter()

        for _ in range(self.max_steps):
            try:
                decision = self.planner({"task": task, "steps": steps})
            except Exception as exc:  # noqa: BLE001 - planner 失败不能炸掉调用方
                return ReActResult(steps=steps, stop_reason="planner_error", error=str(exc))
            if not isinstance(decision, dict):
                return ReActResult(
                    steps=steps,
                    stop_reason="planner_error",
                    error="planner 返回非 dict",
                )
            if "final" in decision:
                return ReActResult(
                    answer=decision.get("final"), steps=steps, stop_reason="final"
                )

            action = str(decision.get("action") or "")
            action_input = decision.get("input") or {}
            if not action:
                return ReActResult(steps=steps, stop_reason="no_tool")
            if not isinstance(action_input, dict):
                return ReActResult(
                    steps=steps,
                    stop_reason="planner_error",
                    error="action input 必须是 dict",
                )

            key = _action_key(action, action_input)
            repeats[key] += 1
            if repeats[key] > self.max_repeats:
                # 同一动作重复太多次：典型死循环，提前终止而不是耗到 max_steps
                return ReActResult(steps=steps, stop_reason="repeated_action")

            if action not in self.tools:
                observation: Any = {"error": f"unknown_tool:{action}"}
            else:
                try:
                    observation = self.tools[action](action_input)
                except Exception as exc:  # noqa: BLE001 - 工具失败转 observation
                    observation = {"error": str(exc)}
            steps.append(
                ReActStep(
                    thought=str(decision.get("thought") or ""),
                    action=action,
                    action_input=action_input,
                    observation=observation,
                )
            )

        return ReActResult(steps=steps, stop_reason="max_steps")
