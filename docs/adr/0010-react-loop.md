# ADR-0010 通用 ReAct 循环：max_steps + 重复动作检测 + 显式终止原因

## 背景
"Agent 怎么避免死循环""到最大步数还失败怎么办"是 Agent 高频追问。

## 决策
`agent/react/loop.py`：
- thought → action → observation，`max_steps` 硬上限；
- **重复动作检测**：同一 (action, input) 超过 max_repeats 即终止（比步数上限更早）；
- 终止原因显式返回：final / max_steps / repeated_action / no_tool / planner_error；
- planner 与 tools 注入，测试用确定性 planner；
- 未知工具/工具异常转成 observation，不炸循环。
- 真实接入：调查子图 `gather` 节点用它做有限步取证（asset→ioc→结论）。

## 取舍
不做并行工具调用/反思重规划（超出核心子集）；生产可在 planner 层接 LLM。

## 验证
`tests/test_react.py`（正常/上限/重复/无工具/异常）、`tests/test_investigation.py`。
