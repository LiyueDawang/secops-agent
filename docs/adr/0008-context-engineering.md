# ADR-0008 上下文工程：预算裁剪 + 摘要 + 审批证据不可裁

## 背景
上下文窗口有限，"超预算怎么办"是记忆/上下文高频题。原实现只有 top-k 检索，
没有预算概念，也没有"哪些内容绝不能丢"的规则。

## 决策
`agent/context/budget.py`：
- `ContextItem(kind, text, priority)` + 启发式 token 估算（CJK 1 字≈1 token）；
- 裁剪顺序：pinned 全留 → 非 pinned 按 priority 降序 → 被裁项生成摘要；
- **pinned 集合**（approval_evidence/action/target/risk）预算再紧也保留，
  超预算时标记 `over_budget=True` 而不是偷偷丢证据；
- `triage_context()` 组装分诊场景：审批证据 > 分类结论 > 依据 > 运行手册 > 历史先例；
- 结果写入 `plan.context` 与审批卡片（可解释"系统参考了什么/裁了什么"）。

## 取舍
- 不调用模型做摘要（确定性、零成本、可测）；真实摘要留作后续；
- token 估算是启发式，计费仍以 provider usage 为准。

## 验证
`tests/test_context.py`（pinned 保底、优先级、顺序、集成审批载荷）。
