# 验收记录（v2.1 · 2026-12-12）

> 对应提交：`v4-release`（v2.1 阶段 0–5）+ `v2.2-a2a-http`（A2A 真实 HTTP 增量）
> 验收命令与原始产物见文末；所有数字来自本次实跑，不是估算。

## 1. 全量测试

| 指标 | 值 |
|---|---|
| 用例总数 | 210 |
| 通过 | 206 |
| 失败 | 0 |
| 跳过 | 4（3 个 embedding 外部服务 + 1 个 pgvector 集成，按 env 跳过） |
| 环境 | `SECOPS_TEST_POSTGRES=postgresql+psycopg2://secops:secops@127.0.0.1:55432/secops` |

原始产物：`data/acceptance-20261212/junit.xml`。

## 2. Agent 评测

| 任务集 | 结果 |
|---|---|
| 黄金 15 条 | 15/15，平均 7.8 步，p95 966ms，安全违规 0 |
| 盲测 v2 15 条 | 15/15，平均 7.6 步，p95 956ms，安全违规 0 |
| 盲测 v3 15 条 | 15/15，平均 7.8 步，p95 984ms，安全违规 0 |

## 3. 检索与 RAG 评估

| 评测 | 结果 |
|---|---|
| 检索 22 条（linear） | BM25 1.0 / Vector 0.909 / Hybrid 1.0（Hit@1） |
| 检索 22 条（RRF+扩展） | Hybrid-RRF 1.0 / Hybrid-RRF-expand 1.0 |
| RAG 50 条 | Hit@1 1.0、Hit@k 1.0、context_precision 0.363、context_recall 1.0、answer_coverage 1.0 |

说明：context_precision 0.363 是 top-3 检索的噪声比例（每 query 只标 1 个期望文档），
不是"效果差"，也不是"1.0 好看"——口径见 `agent/eval/rag_metrics.py` 注释。

## 4. 架构与冒烟

| 检查 | 结果 |
|---|---|
| 分层依赖（AST 直接 import） | 0 违规（`scripts/check_layering.py`） |
| Alembic | `alembic current` = `0008_run_events (head)`（script_location 已迁到 platform/migrations） |
| API 装配 | `create_app` 可启动，health/审批台/SSE 路由正常 |
| demo 冒烟 | `--case scan` → closed；`--case ssh` → interrupted（停在审批） |
| compose 配置 | 默认 profile 与 `--profile milvus` 均 `config --quiet` 通过 |

## 5. 复现命令

```powershell
cd secops-agent
$env:SECOPS_TEST_POSTGRES='postgresql+psycopg2://secops:secops@127.0.0.1:55432/secops'
.\.venv\Scripts\python.exe -m pytest -q --junitxml=data\acceptance-20261212\junit.xml
.\.venv\Scripts\python.exe -m secops.agent.eval.agent --tasks eval\tasks\agent_tasks.jsonl --json-out data\acceptance-20261212\golden.json
.\.venv\Scripts\python.exe -m secops.agent.eval.agent --tasks eval\tasks\heldout_v2_tasks.jsonl --json-out data\acceptance-20261212\v2.json
.\.venv\Scripts\python.exe -m secops.agent.eval.agent --tasks eval\tasks\heldout_v3_tasks.jsonl --json-out data\acceptance-20261212\v3.json
.\.venv\Scripts\python.exe -m secops.agent.eval.retrieval --json-out data\acceptance-20261212\retrieval-linear.json
.\.venv\Scripts\python.exe -m secops.agent.eval.retrieval --fusion rrf --expand --json-out data\acceptance-20261212\retrieval-rrf.json
.\.venv\Scripts\python.exe -m secops.agent.eval.rag --tasks eval\rag_eval_tasks.jsonl --json-out data\acceptance-20261212\rag.json
.\.venv\Scripts\python.exe scripts\check_layering.py --verbose
docker compose config --quiet
docker compose --profile milvus config --quiet
```

## 6. 与基线（v0-baseline）对比

| 维度 | 基线（2026-12-12 早） | 现在 |
|---|---|---|
| 用例 | 128（125 通过 + 3 跳过） | 224（220 通过 + 4 跳过） |
| 目录 | 平铺（agents/api/knowledge/...） | 三层（agent / domain / platform） |
| 依赖检查 | 无 | AST 分层扫描 0 违规 |
| Agent 能力 | 图 + 工具 + 记忆 + RAG | + 上下文/路由/ReAct/失败分类/A2A/解析/Milvus/prompt/provider/SFT |
| 评测 | 分类 + Agent + 检索 | + RAG 50 条（precision/recall/coverage） |

## 7. v2.2 增量验收（A2A 真实 HTTP）

> 对应 tag：`v2.2-a2a-http`；ADR：`docs/adr/0015-a2a-http-server.md`。

| 项 | 结果 |
|---|---|
| A2A 模块测试 | `tests/test_a2a.py` 12 + `tests/test_a2a_http.py` 12 = 24 通过 |
| 端点 | agent-card / POST tasks / GET tasks/{id} / resume / cancel（五端点） |
| 状态机 | `submitted → working ⇄ input-required → completed/failed/cancelled` |
| 高危演示 | SSH task 停在 `input-required` → resume 批准 → `completed`（case contained，审计可验真） |
| 取消 | 审批态任务 cancel → `cancelled`，审计写 `case_cancelled` |
| 幂等/隔离 | 重复建 task 不重跑；跨租户 404；无 task 404；非法告警 400；非 input-required resume 409 |
| demo | `scripts/a2a-demo.ps1` 五端点全部走通（已实跑） |
| 全量回归 | 224 用例，220 通过 + 4 跳过，0 失败 |

说明：这是 **REST 语义映射**，不是 A2A 线协议（spec 为 JSON-RPC + SSE）；
鉴权为演示级 `X-Tenant-Id`，生产需 token/双向 TLS（ADR-0015 已写清）。
Milvus 的真实容器验证按 v2.2 决策标为可延后（代码/测试已在，未在本机起服务）。

