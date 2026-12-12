# ADR-0009 意图路由：规则优先 + LLM 可选 + 低置信兜底

## 背景
题库"意图识别/路由"高频（48 次）。原实现把 rule→动作映射塞在 decide 里，
没有独立路由层，也讲不清"未知意图怎么办"。

## 决策
`agent/routing/router.py`：
- `IntentRule` 关键词规则表（ssh/fim/web/compliance…），评分高者胜；
- 规则未命中时可选注入 `llm_router`；`route` 非法或 `confidence<0.6` 兜底 triage；
- 路由结论写入 state.routing，**只作建议**，不改变主链决策；
- `SECOPS_ROUTING=0` 可整体关闭。

## 取舍
- 规则表覆盖已知规则类型；语义相近但关键词不同的场景需要 embedding/LLM；
- 兜底策略是"宁可多走主链"，不把案件丢进无人处理的路径。

## 验证
`tests/test_routing.py`（规则命中/合规路由/LLM 高置信/低置信兜底/异常兜底/开关）。
