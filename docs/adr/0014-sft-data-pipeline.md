# ADR-0014 SFT 数据管道：样本结构 + 防泄漏 + 稳定划分（不训练）

## 背景
微调（42 次）高频，但真实 GPU 训练成本高、易污染评测。项目选择"数据与配置做全，
训练不做"。

## 决策
`agent/eval/sft_data.py`：
- 评测任务 → instruction/input/output 样本（动作/严重度/工具序列/是否审批）；
- **防泄漏**：heldout v1/v2/v3 与 RAG 评估集的 task_id/query 进入密封集合，
  命中即抛 `DataLeakError`，宁可不产数据；
- train/dev/test 按 task_id 哈希分桶（70/15/15），可复现；
- 输出 train/dev/test.jsonl + stats.json（动作分布）。

## 边界
不训练、不做 LoRA 超参搜索；训练侧只给配置模板与数据格式，面试讲清
"数据构造/防泄漏/评估"三件事即可。

## 验证
`tests/test_sft_data.py`（结构/泄漏拦截/稳定划分/统计）。
