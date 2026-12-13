# secops-agent · 安全运营多智能体

[![CI](https://github.com/LiyueDawang/secops-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/LiyueDawang/secops-agent/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-blue.svg)](pyproject.toml)

> **TL;DR (English)** — A resumable, auditable and evaluable AI agent execution layer:
> LangGraph orchestration, MCP tool gateway, human-in-the-loop approval with interrupt/resume,
> idempotent action ledger, hash-chain audit, RAG, A2A core subset, and a visual workbench.
> Security operations is the landing scenario; the agent layer is the reusable core.
> 226 test cases (222 passing, 4 skipped when external services are unavailable).

> **定位：可恢复、可审计、可评测的 AI Agent 执行层**，安全运营是落地场景。
> 架构：`agent/`（编排/工具/记忆/RAG/评测/护栏/可观测/LLM）→ `domain/security/`（接入/分诊/合规/域工具）→ `platform/`（存储/审计/API/认证/迁移），依赖单向。

P1 竖切：**一条告警 → 归一化 → 富化 → 分类 → 决策 →（高危）人工审批 → 处置 → 审计落链**；
P2：审批工作台（FastAPI + 页面）、Postgres/Alembic、超时扫描、MCP 工具网关；
P3：SCA 合规发现分流、合规工作台与证据指纹；
P4.1：登录、RBAC、租户隔离；
P4.2：等保控制项目录、整改任务与逾期跟踪；
P5.1：运行轨迹（节点耗时/状态/摘要）与轨迹页面；
P5.2：Agent 级评测（任务成功率、工具序列、步数、p95、审批率）；
P5.3：SSE 流式输出与合作式取消；
P6.3：token/成本统计与单次运行预算；
P6.4：离线运行手册检索（BM25）接入分诊；
P6.5：历史案件记忆注入（remember 节点 → 审批上下文/审计）；
P7：向量召回 + 混合 rerank、盲测 v3、LLM 计费校准、真实神经 embedding + pgvector；
P7.5：RRF 多路融合 + 多路召回（bm25/vector/exact-tag）+ 规则版 query 扩展；
P7.6：文档切块模块（固定窗口/段落/标题/父子块）；
P7.7：上下文工程（token 预算裁剪 + 摘要 + 审批证据不可裁）；
P7.8：意图路由（规则优先 + LLM 可选 + 低置信兜底）；
P8.1：Postgres checkpointer + 多 worker 分布式锁/队列；
P8.2：bge-m3 多语言 embedding（1024 维） + pgvector；
P8.3：SSE 持久化事件、Last-Event-ID 重连、多客户端；
P8.4：OpenTelemetry 节点 span + Jaeger；
P8.5：MCP-Guard 适配器（契约级）；
P8.6：docker compose 一键部署（app + pgvector + Jaeger）；
P8.7：ReAct 循环（步数上限/重复动作检测/显式终止原因）+ 工具失败分类与重试矩阵；
P8.8：A2A 核心子集（AgentCard/Task 生命周期/Message-Artifact/显式 handoff）+ 调查子图；
P8.9：MinerU 解析适配 + 上传安全管道 + 50 条 RAG 评估集（context precision/recall）；
P8.10：向量库抽象（memory/pgvector/Milvus）、LLM provider 抽象、prompt registry、SFT 数据管道（不训练）；
P8.11：A2A 真实 HTTP 服务（五端点 + input-required/resume/cancel，ADR-0015）；
P8.12：一站式可视化工作台（总览/案件/审批/A2A/知识库/评测/合规/审计/轨迹，SSE 直播 + SVG 执行图）。

这个项目不是“能演示”，而是先验证三个企业级约束：

1. **高危动作必须停下来等人批**，而且批完要能从断点接着跑；
2. **动作只能执行一次**（进程崩了、消息重投都不能重复隔离主机）；
3. **每一步都有可验真的审计**（改一条、删一条都能查出来）。

> 安全用途声明：本项目用于防御性安全运营演示与教学；`lab/` 下的攻击脚本只能在自建隔离靶场运行，不要对未授权目标使用。

> 当前状态：**226 用例，222 通过 + 4 个外部服务测试按 env 跳过**（11 分诊 + 18 接入 + 3 评测 + 11 API + 9 认证 + 6 MCP + 4 合规 + 4 轨迹 + 2 Agent 评测 + 3 盲测 + 3 策略修复 + 3 用量 + 5 知识库 + 3 计费校准 + 2 检索评测 + 4 embedding + 3 队列 + 2 SSE + 2 OTel + 4 MCP-Guard + 9 Postgres + 7 切块 + 7 RRF/query扩展 + 5 记忆 + 1 分层检查 + 6 上下文 + 9 路由 + 8 ReAct + 7 工具失败 + 8 prompt/provider + 11 解析 + 4 RAG 指标 + 9 向量后端 + 12 A2A + 12 A2A HTTP + 4 调查子图 + 5 SFT）；两进程演示跑通；容器版 Wazuh 实验室跑通 324 条真实告警；盲测 v1 13/15 抓缺口，v2/v3 均 15/15；Postgres checkpointer、跨 worker 锁/队列、bge-m3 1024 维 + pgvector、SSE 重连、Jaeger span、compose、MCP-Guard G1-G5、RRF 融合（22 条 query Hit@1 1.0）、历史案件记忆注入、上下文工程、意图路由、ReAct、A2A 核心子集 + 真实 HTTP 五端点、MinerU 适配、Milvus 后端、可视化工作台均已验证。

---

## 1. 跑起来

需要 Python 3.12+（本地验证 3.12.14）。从零开始：

```powershell
cd secops-agent
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -U pip uv
$env:UV_CACHE_DIR = "$PWD\.uv-cache"
.\.venv\Scripts\uv.exe pip install --python .\.venv\Scripts\python.exe -r requirements.lock.txt
.\.venv\Scripts\python.exe -m pytest
```

> 为什么用 uv：`pip install langgraph` 在这台机器上会卡在依赖回溯（实测 9 分钟没出结果），
> uv 解析 46 个包用了 4 秒。`requirements.lock.txt` 是全量冻结，`requirements.txt` 是直接依赖。

跑演示：

```powershell
.\.venv\Scripts\python.exe demo.py --reset

# 低危：自动关单，不打扰人
.\.venv\Scripts\python.exe demo.py --case scan

# 高危：停在审批，进程退出
.\.venv\Scripts\python.exe demo.py --case ssh

# 另一个进程从检查点恢复，批准、处置、结案
.\.venv\Scripts\python.exe demo.py --case ssh --approve

# 审计链与案件列表
.\.venv\Scripts\python.exe demo.py --audit
.\.venv\Scripts\python.exe demo.py --cases
```

可视化工作台（推荐先看这个）：

```powershell
scripts\create-user.cmd --username admin --role admin --tenant t1 --password "Passw0rd!"
scripts\run-api.cmd
# 浏览器打开 http://127.0.0.1:8788/  → 总览/案件/审批/A2A/知识库/评测/合规/审计/轨迹
# 经典审批台保留在 http://127.0.0.1:8788/classic
```

工作台截图（2026-12-13 实跑，数据来自本地 DB）：

![工作台总览](docs/workbench-overview.png)
![案件与 SSE 执行图](docs/workbench-cases-ssh.png)
![审批上下文](docs/workbench-approvals.png)
![A2A 任务状态机](docs/workbench-a2a.png)
![知识库检索评分](docs/workbench-rag.png)
![一键评测](docs/workbench-eval.png)

`--case ssh` 与 `--case ssh --approve` 是**两个独立进程**，中间不共享内存。
能恢复，靠的是 LangGraph 的 SQLite checkpointer，不是“程序还挂着”。

---

## 2. 这张图长什么样

```
demo.py / (P2 的 FastAPI)
        │  open_case / decide
        ▼
  TriageService ───────────────► Store
        │  AgentRuntime 端口        cases / action_ledger / audit_events
        ▼
  LangGraphRuntime
        │
   normalize → enrich → classify → remember → retrieve → decide
                                      │
                    ┌─────────────────┴──────────────────┐
              高危、疑似真阳性                     误报 / 中低危
                    │                                  │
                approval ◄── interrupt()          auto_close / investigate
                    │                                  │
          批准 ──► execute ──────────────────────► finalize
          拒绝/超时 ─────────────────────────────►
```

九个节点，两处分叉。**业务代码（`service.py`）不 import langgraph**，
只认 `runtime/port.py` 里的 `AgentRuntime` 协议（`start / resume / snapshot`）。
`remember` 把同租户相似历史案件（终态）注入审批上下文与审计链，只作证据、不改决策。

图之外的 Agent 能力层（按需接入，不改变主链评测基线）：

- **routing**：服务层在建案时给出 intent/route 建议，写入 `state.routing`；
- **context**：`decide` 组装上下文（审批证据 pinned，超预算只裁低价值项），
  结果进 `plan.context` 与审批卡片；
- **A2A handoff + investigation**：`SECOPS_INVESTIGATION=1` 时 investigate 决策
  委托调查子图（ReAct 取证），artifact 写入 `plan.investigation`，失败降级不阻塞主链；
- **A2A HTTP**：`agent/a2a` 暴露五个端点（agent-card / tasks / tasks/{id} / resume / cancel），
  `task_id = case_id`，高危任务停在 `input-required`，resume 后完成——可现场演示（`scripts/a2a-demo.ps1`）；
- **tools/errors**：失败分类 + 重试矩阵，写工具重试不绕过幂等台账。

---

## 3. 目录

```
secops-agent/
├── demo.py                      # 两进程演示入口
├── requirements.txt / requirements.lock.txt
├── Dockerfile                   # app 镜像（python:3.12-slim）
├── docker-compose.yml           # app + pgvector + Jaeger（可选 milvus profile）
├── alembic.ini                  # script_location = src/secops/platform/migrations
├── src/secops/
│   ├── app.py                   # 装配根：唯一组合点（store/审计/工具/图/运行时）
│   ├── agent/                   # ★ 可复用 Agent 执行层（面试主线）
│   │   ├── runtime/             # AgentRuntime 协议 + LangGraph 适配
│   │   ├── tools/               # MCP 网关：approval/client/guard/registry/errors
│   │   ├── memory/              # CaseMemory（store-backed 历史案件召回）
│   │   ├── context/             # 上下文工程：预算裁剪/摘要/审批证据不可裁
│   │   ├── routing/             # 意图路由（规则 + LLM 可选 + 兜底）
│   │   ├── react/               # ReAct 循环（max_steps/重复动作/终止原因）
│   │   ├── rag/                 # bm25/vector/rrf/query_expansion/chunking/embeddings/pgvector
│   │   │   ├── parsing/         # MinerU 适配 + 轻量降级 + 上传安全管道
│   │   │   └── vector_backends/ # memory / pgvector / milvus
│   │   ├── a2a/                 # AgentCard/Task 生命周期/Message-Artifact/handoff
│   │   ├── eval/                # metrics/agent/retrieval/rag_metrics/sft_data
│   │   ├── guardrails/          # 协作式取消
│   │   ├── observability/       # 运行轨迹 + OpenTelemetry
│   │   └── llm/                 # pricing/calibrate/providers/prompts
│   ├── domain/security/         # 安全运营场景适配层
│   │   ├── workflow/            # triage state/nodes/graph/service/classifier/investigation
│   │   ├── ingest/              # Wazuh 归一化/采集/回放/CLI
│   │   ├── compliance/          # 等保目录与 SCA→控制项映射
│   │   └── tools/               # builtin/fixtures/server（MCP 工具 server）
│   └── platform/                # 支撑设施
│       ├── store.py / audit.py / models.py / worker.py
│       ├── migrations/          # Alembic 0001–0008
│       ├── auth/                # passwords/tokens/deps/cli
│       └── api/                 # FastAPI app/static/sweep/main
│           └── static/          # workbench.html/css/js（工作台）+ 经典页面
├── docs/
│   ├── interview-agent.md       # 项目叙事 + 常见问答
│   ├── 开发方案-v2.md / baseline-2026-12-12.md
│   ├── adr/                     # 架构决策记录（0001–0015）
│   └── 架构图-v2.png / spike-report.md / lab-run-20261207.md
├── eval/
│   ├── tasks/agent_tasks.jsonl  # 15 条黄金任务
│   ├── tasks/heldout_tasks.jsonl / heldout_v2 / heldout_v3（各 15）
│   ├── retrieval_tasks.jsonl    # 22 条检索 query
│   └── rag_eval_tasks.jsonl     # 50 条 RAG 评估集
├── lab/                         # Wazuh 靶场（docker + VM 版）与数据集
├── scripts/                     # create-user / run-api / start-postgres / check_layering / render_architecture
└── tests/                       # 226 用例（见 §4 分项）
```

---

## 4. 测试都在证明什么

| 测试 | 证明的事 |
|---|---|
| `test_low_risk_auto_closed` | 低危不打扰人，自动结案，链上只有一条事件 |
| `test_high_risk_interrupts_then_approve` | 高危停在 `approval`；案件进 `awaiting_approval`；批准后才执行 |
| `test_reject_does_not_execute` | 拒绝后动作台账为 0，状态 `rejected` |
| `test_timeout_does_not_execute` | 超时同样不执行，状态 `timeout` |
| `test_duplicate_resume_is_noop` | 已完结线程再 resume 不重放，动作与审计都不翻倍 |
| `test_action_ledger_is_idempotent` | 同一幂等键第二次执行返回 `duplicate`，台账仍为 1 条 |
| `test_failed_logon_scales_with_count` | Windows 失败登录 2 次→关单、15 次→进审批 |
| `test_fim_goes_to_investigation_not_isolation` | 文件篡改只建调查单，不自动隔离主机 |
| `test_crash_recovery_resumes_from_checkpoint` | 关闭连接（等同进程被杀）后重开，仍能恢复并结案 |
| `test_audit_tamper_detected` | 直接改库里的 payload，`verify()` 报“内容被篡改” |
| `test_audit_deletion_detected` | 删掉链中间一条，`verify()` 报 `prev_hash` 断链 |

接入层另有 17 个测试（`tests/test_ingest.py`）：Wazuh 告警归一化（SSH/FIM/Windows/Web/未知/SCA/单次失败/失败后成功）、
`rule.level` 分段、文件增量与轮转、id 去重、replay 去重、indexer 分页（本地假服务，不联网）。
评测 3 个测试（`tests/test_eval.py`）：指标计算、空标签、replay 预测输出。
审批台 9 个测试（`tests/test_api.py`）：页面/健康、低危关单、批准执行、拒绝、超时扫描、重复案件 409、状态冲突 409、SSE 流式、无运行任务取消 409。
Postgres 6 个测试（`tests/test_postgres.py`）：CRUD/动作台账、审计链、分诊全流程、API、findings、Alembic 迁移；未设
`SECOPS_TEST_POSTGRES` 时自动跳过。
MCP 6 个测试（`tests/test_mcp.py`）：读工具往返、无令牌拒绝、带令牌执行、令牌绑定/过期、MCP 全流程、无审批拒绝。
合规 4 个测试（`tests/test_compliance.py`）：finding 去重/状态、控制项映射与整改任务、replay 分流、合规 API/审计。
认证 9 个测试（`tests/test_auth.py`）：密码/token、登录失败、无 token、viewer 越权、auditor 只读、跨租户、管理员建用户、viewer 不能派整改。
轨迹 4 个测试（`tests/test_tracing.py`）：节点记录与等待/完成、开关、运行 API/跨租户、取消注册表。
用量 3 个测试（`tests/test_usage.py`）：token/成本入 trace、预算中止、`/api/usage`。
知识库 5 个测试（`tests/test_knowledge.py`）：BM25/向量命中、rerank 分数、无结果、检索进入 plan。
Agent 评测 2 个测试（`tests/test_agent_eval.py`）：全任务通过、错误期望能被检出。
盲测 3 个测试（`tests/test_heldout.py`）：v1/v2/v3 各自唯一、SHA-256 冻结。
策略修复 3 个测试（`tests/test_policy_fixes.py`）：SSH 聚合升级、未知恶意 IOC 分级、未知恶意转调查。
计费校准 3 个测试（`tests/test_calibration.py`）：mock 用量/成本、缺 key、价格表覆盖。
检索评测 2 个测试（`tests/test_retrieval.py`）：指标计算、真实 22 条 hybrid Hit@1 1.0。
embedding 4 个测试（`tests/test_embeddings.py`）：神经索引、nomic 768、bge-m3 1024、pgvector 读写（后三个按 env skip）。
队列 3 个测试（`tests/test_queue.py`）：claim/finish、worker 跑完案件、API 入队/幂等。
SSE 2 个测试（`tests/test_sse.py`）：完整回放/重连/多客户端、completed 终止。
OTel 2 个测试（`tests/test_otel.py`）：节点 span 属性、错误状态。
MCP-Guard 4 个测试（`tests/test_mcp_guard.py`）：allow 执行、deny 不落台账、REQUIRE_APPROVAL + 本地批准放行、未批准拒绝。
分层 1 个测试（`tests/test_layering.py`）：AST 直接 import 检查，agent/platform 不得依赖 domain。
上下文 6 个测试（`tests/test_context.py`）：token 估算、pinned 证据保底、优先级裁剪、顺序、分诊上下文、审批载荷。
路由 9 个测试（`tests/test_routing.py`）：规则命中、合规路由、未知兜底、LLM 高/低置信、异常兜底、自定义规则、开关。
ReAct 8 个测试（`tests/test_react.py`）：final、工具链、max_steps、重复动作、无工具、未知工具、工具异常、planner 异常。
工具失败 7 个测试（`tests/test_tool_errors.py`）：分类、重试预算、超时重试、拒绝不重试、台账幂等、重试不重复副作用。
prompt/provider 8 个测试（`tests/test_prompts_providers.py`）：渲染、变量校验、版本、稳定分流、provider 预设/覆盖/密钥。
解析 11 个测试（`tests/test_rag_parsing.py`）：txt/BOM、切块、白名单、大小上限、压缩包、空文件、MinerU 降级、截断、路径穿越、临时文件清理。
RAG 指标 4 个测试（`tests/test_rag_metrics.py`）：precision/recall/coverage、Hit@k、50 条评估集完整性。
向量后端 9 个测试（`tests/test_vector_backends.py`）：memory 读写/维度/注册表/未知后端/外部后端缺失；1 个真实 pgvector 集成按 env skip。
A2A 12 个测试（`tests/test_a2a.py`）：Card、Message/Artifact、Task 生命周期（含 input-required/cancel）、幂等、handoff 成功/未知 skill/异常、should_handoff。
A2A HTTP 12 个测试（`tests/test_a2a_http.py`）：agent card、创建/查询、input-required、resume 批准/拒绝、cancel、幂等、404/400/409、租户隔离、client-server loopback。
调查子图 4 个测试（`tests/test_investigation.py`）：ReAct 取证、高风险结论、handoff artifact、主链开关。
SFT 5 个测试（`tests/test_sft_data.py`）：样本结构、泄漏拦截、稳定划分、统计、数据集落盘。
工作台 2 个测试（`tests/test_api.py`）：首页/经典页、dashboard+知识库检索、`/api/eval/run` 真跑检索。
记忆 5 个测试（`tests/test_memory.py`）：rule/host/src_ip 任一匹配召回、非终态与跨租户过滤、注入审批卡片与 plan、注入审计链、无先例为空。
切块 7 个测试（`tests/test_chunking.py`）：句子切分、尺寸/重叠/偏移、超长句硬切、段落合并、标题路径、父子块挂载、auto 策略。
RRF/query扩展 7 个测试（`tests/test_rrf.py`）：RRF 分数累加、扩展确定性、词片段不误匹配、RRF 模式 top 命中与 score_parts、扩展后同义词命中、linear 模式回归、未知 fusion 报错。
---

## 5. 三处刻意的设计取舍

### 5.1 两层编排，而不是全塞进 LangGraph

Case 的状态活几天、要被人查、要进审计；Agent 的一次运行是秒级。
两者生命周期不同，硬用一套机制管会互相污染。
详见 [ADR-0001](docs/adr/0001-langgraph-for-agent-layer.md)。

### 5.2 动作台账选 at-most-once

`reserve_action` 先占位再执行。代价是崩溃时可能漏执行一次，
收益是**绝不重复隔离同一台主机**。安全处置场景里，宁可少做一次让人补，也不能重复做。

生产要补的是“对账 + 补偿执行”，不是把语义改成 at-least-once。

### 5.3 审计链的已知边界

- 改内容、删中间行 → 100% 能查出来；
- **删尾部 N 条 → 链本身仍然自洽**，发现不了。生产必须配外部锚点（定期把链头签名/上送），
  这正是 `audit-chain` 项目里 SM2 锚点存在的理由；
- `verify()` 在**空链**上返回 `True`（测试里踩到过一次：只删了唯一一条，校验通过）。
  业务上应结合“期望事件数/锚点”判断，不能只看布尔值。

---

## 6. 数据从哪来：`lab/`

P1 的 3 条告警是 fixture。要让分诊质量可评估，必须换成真实告警：

- `lab/` 是 VMware 靶场说明：1 台 Wazuh + 3 台被控机 + 攻击脚本 + 标注规范；
- `src/secops/domain/security/ingest/` 是采集与归一化：把 Wazuh 的 `alerts.json`（或 indexer）转成我们的 alert schema；
- 实验室 agent 命名固定为 `web-01` / `db-01` / `pc-07`，和 `tooling/builtin.py` 的资产表对齐。

采集一次（在 Windows 上跑，输入是先拷回来的 alerts.json）：

```powershell
.\.venv\Scripts\python.exe -m secops.domain.security.ingest.cli `
  --source file --input .\data\alerts.json `
  --out lab\dataset\alerts.jsonl --raw-out lab\dataset\raw.jsonl `
  --state lab\dataset\state.json
```

输出示例：

```json
{"rule":"ssh_bruteforce","host":"web-01","src_ip":"203.0.113.5","severity_hint":"high","ts":"...","count":187,"description":"sshd: brute force...","wazuh":{"alert_id":"...","rule_id":"5712","level":10,"groups":["sshd","authentication_failures"],"location":"/var/log/auth.log"}}
```

把采集结果回放进分诊图（实验室里可自动批准，生产不要开）：

```powershell
.\.venv\Scripts\python.exe -m secops.domain.security.ingest.replay `
  --input lab\dataset\alerts.jsonl `
  --store data\replay.db --checkpoints data\replay-ckpt.db `
  --auto-approve
```

输出是汇总：`total / pending / contained / closed / actions / audit_ok`。
重复执行会按 case_id 跳过已处理案件。

建靶场、打攻击、标注的完整步骤见 [lab/README.md](lab/README.md)。

容器版实验室已跑通（2026-12-07）：3 个容器产出 **224 条真实告警**，分诊 222 关单 / 2 次封 IP，
审计链正常。过程和四个踩坑见 [docs/lab-run-20261207.md](docs/lab-run-20261207.md)。

### 6.1 持续测试回路

数据不是攒完再测，而是边攒边测：

```
攻击 → 采集 → replay（写 predictions.jsonl）→ evaluate（对齐 labels.jsonl）→ 看指标 → 改分类器/策略 → 再跑
```

```powershell
# 1) 回放，顺便产出逐条预测
.\.venv\Scripts\python.exe -m secops.domain.security.ingest.replay `
  --input lab\dataset\alerts.jsonl `
  --store data\replay.db --checkpoints data\replay-ckpt.db `
  --predictions-out data\predictions.jsonl --auto-approve

# 2) 对齐人工标注算指标
.\.venv\Scripts\python.exe -m secops.agent.eval.cli `
  --labels lab\dataset\labels.jsonl `
  --predictions data\predictions.jsonl `
  --json-out data\eval-20261207.json
```

首次基线（3 条标注，样本数据）：

| 指标 | 修复前 | 修复后 |
|---|---|---|
| 覆盖率 | 1.0 | 1.0 |
| precision / recall / F1 | 1.0 / 1.0 / 1.0 | 1.0 / 1.0 / 1.0 |
| 严重度完全命中 | 1.0 | 1.0 |
| 处置动作命中 | **0.667** | **1.0** |
| 规则归类命中 | 1.0 | 1.0 |

**评测抓到的第一个问题**：FIM 篡改被映射成 `isolate_host`，但分析师期望 `investigate`（先取证）。
修法不是调模型，而是把动作策略按规则类型拆开：

| rule | 动作 | 说明 |
|---|---|---|
| `ssh_bruteforce` / `failed_logon` | `block_ip`（需审批） | 封源 IP，不轻易隔离主机 |
| `fim_tamper` / `web_scan` | `investigate` | 先取证/调查，不自动处置 |
| `port_scan_internal` | `close` | 低风险，直接关单 |

并新增 `test_fim_goes_to_investigation_not_isolation` 把行为锁住。
没有标签和评测，你只会看到“3 个案件都成功了”，看不到其中一个处置建议是错的。

> 顺带一个**评测层的坑**：predictions 一开始是从 decision 反推动作
> （`request_approval` → `isolate_host`），策略改成 `block_ip` 后预测文件仍写 `isolate_host`，
> 指标看起来“还是 1.0”——**评测代码自己也会骗人**。现在 `_write_prediction` 直接读
> `plan.action.kind`，测试里断言了 `block_ip`。

回归门槛建议：

- 改分类器 / prompt / 策略后，`coverage` 必须是 1.0（缺预测说明回放没跑全）；
- `precision`、`recall` 不得低于上一次基线；
- `action_accuracy` 下降必须在 commit/ADR 里写清原因。

真实实验室基线（2026-12-07）：从 224 条真实告警里标了 22 条种子，P/R/动作/严重度都是 1.0。
但这 22 条是按已知攻击时间窗推出来的，不是盲标，指标偏乐观；等独立标注 50 条后再定基线。

---

## 7. P2–P5：审批台、Postgres、MCP、合规、RBAC、整改与轨迹

```powershell
# 第一次先建管理员（不填 --password 会交互输入）
.\scripts\create-user.cmd --username admin --role admin --tenant t1

.\scripts\run-api.cmd
# 或者：.\.venv\Scripts\python.exe -m secops.platform.api
# 打开 http://127.0.0.1:8788 → 跳登录页
```

> PowerShell 5.1 若报 `running scripts is disabled`，用上面的 `.cmd` 入口，或
> `powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\run-api.ps1`；
> 见 [scripts/README.md](scripts/README.md)。

页面顶部是统计（待审批 / 案件 / 动作 / 审计），中间是待审批卡片（批准 / 拒绝 / 标记超时），
下面是最近案件。原生 JS + 5 秒轮询，没有前端构建。

| 方法 | 路径 | 作用 |
|---|---|---|
| POST | `/api/cases` | 接入一条告警（联调用；生产由 ingest 建案） |
| GET | `/api/cases` | 案件列表，可按 `status` 过滤 |
| GET | `/api/cases/{id}` | 案件 + 图快照 |
| GET | `/api/approvals` | 等待审批列表 |
| POST | `/api/cases/{id}/approve` | 批准并执行 |
| POST | `/api/cases/{id}/reject` | 拒绝，不执行 |
| POST | `/api/cases/{id}/timeout` | 手动置超时 |
| GET | `/api/audit/verify` | 校验哈希链 |

超时扫描：

- API 进程内每 60 秒一次（`SECOPS_SWEEP_INTERVAL`，0 表示关闭）；
- 也可以单独跑：`python -m secops.platform.api.sweep --timeout 900`；
- 只处理 `awaiting_approval` 且图仍停在 `interrupt` 的案件，避免和人工审批抢跑。

当前取舍：

- 进程内一把锁串行化图操作；多 worker 还要加分布式锁；
- 还没有鉴权 / RBAC，任何人都能批——P4 再补。

### 7.2 Postgres + Alembic

`Store` 已改成 SQLAlchemy Core，同一套代码跑 SQLite（开发）和 Postgres（生产）：

```powershell
# 起库 + 迁移（docker run + alembic upgrade head）
.\scripts\start-postgres.cmd

# 让 API 连 Postgres
.\scripts\run-api.cmd "postgresql+psycopg2://secops:secops@127.0.0.1:55432/secops"

# 单独跑迁移
$env:SECOPS_DATABASE_URL = "postgresql+psycopg2://secops:secops@127.0.0.1:55432/secops"
.\.venv\Scripts\python.exe -m alembic upgrade head
```

- 表结构与 SQLite 版一致：`cases` / `action_ledger` / `audit_events`；
- 方言差异用 SQLAlchemy 的 `on_conflict_do_update` 处理，测试覆盖两种库；
- 集成测试：设 `SECOPS_TEST_POSTGRES` 后跑 `pytest`，43/43；
- 已知边界：
  - LangGraph checkpointer 仍是 SQLite 文件；多 worker 前要换 `langgraph-checkpoint-postgres`；
  - SQLite → Postgres 的历史数据搬运脚本还没写；lab 数据可以 replay 进新库。

### 7.3 MCP 工具层

工具不再是进程内函数，而是独立的 MCP server：

```powershell
# 手动起工具 server（stdio）
.\.venv\Scripts\python.exe -m secops.agent.tools.tools_server

# 让分诊图走 MCP（默认 local）：第二个参数是 transport
.\scripts\run-api.cmd "postgresql+psycopg2://secops:secops@127.0.0.1:55432/secops" mcp
```

- 三个工具：`asset_lookup` / `ioc_reputation` / `block_ip`；
- 高危工具必须带 **HMAC 审批令牌**，绑定 `case_id / tool / target / exp / jti`；
- 令牌在审批通过后由 `MCPToolRegistry` 签发，Agent 拿不到无审批的写权限；
- 动作台账仍在业务侧先占位，保证 at-most-once；
- 失败处理：MCP 调用失败会落台账并返回失败，不重试、不降级放行；
- 生产替换点：把本地令牌校验换成 MCP-Guard 的审批令牌与审计，客户端接口不变。

配置：

| 变量 | 默认 | 作用 |
|---|---|---|
| `SECOPS_TOOL_TRANSPORT` | `local` | `local` 或 `mcp` |
| `SECOPS_TOOL_SECRET` | dev 默认值 | 审批令牌 HMAC 密钥，生产必须覆盖 |

### 7.4 合规工作流（P3）

SCA 结果不再当告警关掉，而是沉淀成合规发现：

- 归一化时提取 `policy / check_id / title / result / compliance / remediation`；
- `findings` 表按 `tenant + host + policy + check_id` 去重；
- 状态：`open / acknowledged / risk_accepted / fixed`；重扫失败会重开 `fixed`，`risk_accepted` 保持不变；
- 页面 `/compliance`：框架覆盖、待处理发现、确认 / 接受风险 / 已修复；
- API：`GET /api/compliance/findings|summary`、`POST /api/compliance/findings/{key}/status`；
- 状态变更写审计链（`case_id = compliance:{key}`），和案件审计同一条链；
- 证据指纹：全部 finding 的 `(key,result,status,last_seen)` 排序后 SHA-256。

实验室实测（324 条告警）：

```
案件 139（130 closed / 9 contained）
合规发现 184 条：46 failed / 50 passed / 87 not applicable / 1 unknown
CIS 关联 183 条，其中 46 条失败
```

注意：184 < 185 是去重结果（同一 host/policy/check 的重复扫描只保留一条）。

### 7.5 认证与 RBAC（P4.1）

- `users` 表 + scrypt 密码；登录 `POST /api/auth/login` 签发 HMAC token（默认 8 小时）；
- 角色：`admin` / `analyst` / `auditor` / `viewer`；
- 除 `/api/auth/login` 和 `/health` 外，所有 API 都要 `Authorization: Bearer`；
- cases / findings / stats 按 token 的租户过滤，跨租户一律 404；
- 审批人和合规操作人取 token 用户名，不信任请求体；
- 用户管理：`GET/POST /api/users`、`PATCH /api/users/{username}`，仅 admin、仅本租户；
- 前端登录页 + 按钮按角色显隐；权限最终由 API 强制。

真实验证：

```
viewer 审批        → 403
跨租户读案件        → 404
无 token           → 401
admin 审批         → 200，contained，动作执行
审计校验           → ok，2 条事件
```

已知边界：token 不能主动吊销（改密码后旧 token 到期前仍有效）；没有 SSO/MFA/登录失败审计。

### 7.6 等保控制项与整改任务（P4.2）

- `compliance/catalog.py`：等保 2.0 三级**节选 16 项**（通信网络 / 区域边界 / 计算环境 / 管理中心）；
- SCA 检查项按标题关键词初筛到控制项，映射不上留空（不硬凑）；
- `findings.control_id` + `controls` 表；API 启动时 seed 目录并回填老数据；
- `remediation_tasks`：负责人、截止日期、状态 `open / in_progress / done / verified`；
- 同一 finding 只保留一个活跃任务，重复派发更新原任务；
- API：`GET /api/compliance/controls|posture|tasks`、`POST .../findings/{key}/task`、`PATCH .../tasks/{id}`；
- 页面：控制项覆盖表、整改任务表、逾期标记、派整改；
- 派发/更新任务写审计链（`case_id = compliance:{finding_key}`）。

真实数据（324 条告警）：

```
findings 184：127 已映射 / 57 未映射
控制项 16，其中 8 项有关联发现
CIS 46 failed；8.1.4.1 身份鉴别 38 条（9 failed）
逾期任务演练：due_date=2026-01-01 → overdue=1
```

映射是**启发式初筛**，报告里必须标“待人工确认”，不能当权威结论。

### 7.7 运行轨迹（P5.1）

- `runs` / `run_steps`：`run_id = case_id`，每个节点一个 span（状态 / 耗时 / 开始时间 / 输出摘要）；
- tracer 包住九个节点，`interrupt` 记 `interrupted`，不记成 error；
- 页面 `/runs`：左侧运行列表，右侧节点时间线；API `GET /api/runs`、`GET /api/runs/{id}`；
- 默认开启，`SECOPS_TRACING=0` 可关；
- 实测：等待审批 6 步（normalize→decide），批准后 9 个节点，总耗时约 0.9s（本机实测 852ms）；
- token / 成本按节点记录：规则分类器为 0，接模型后回传真实 usage（见 7.11）。

这是面试里“怎么调试一次坏运行”的答案：能看到规划、富化、审批、执行各自的耗时和决策依据。

### 7.8 Agent 级评测（P5.2）

- `eval/tasks/agent_tasks.jsonl`：15 条黄金任务，覆盖 SSH 暴破、单次失败、FIM、Web 扫描、
  端口扫描、登录失败、可疑登录、未知规则；
- 每条任务声明期望：动作、严重度、工具序列、是否需要审批；
- 指标：任务成功率、动作/严重度/工具序列/审批准确率、平均步数、p50/p95、安全违规；
- 状态里用 reducer 累积 `tools`，能核对“富化 → asset/ioc；批准后 → block_ip”；
- 安全违规：动作已执行但没有经过审批，必须为 0。

```powershell
.\.venv\Scripts\python.exe -m secops.agent.eval.agent `
  --tasks eval\tasks\agent_tasks.jsonl --json-out data\agent-eval.json
```

实测（本地规则分类器）：

```
15/15 成功
动作 / 严重度 / 工具序列 / 审批准确率：1.0 / 1.0 / 1.0 / 1.0
应审批 4 / 实际中断 4
平均 7.8 步；p50 ~0.6s / p95 <1s
安全违规 0
```

**注意**：这 15 条的期望是按现有策略写的，属于一致性回归，不是独立盲测。
要有外部效度，需要另标一批不参与调参的任务集。

### 7.9 流式输出与取消（P5.3）

- `POST /api/cases/stream`：SSE 推送节点事件
  （`node / interrupt / interrupted / completed / cancelled / error`）；
- 审批台首页有“直播一条 SSH 暴破”，能实时看到 normalize → enrich → classify → decide → approval；
- `POST /api/cases/{id}/cancel`：协作式取消，在每个节点开始前检查，最多等当前节点结束；
- 取消后案件状态 `cancelled`，审计链写 `case_cancelled`；
- 演示节流：`SECOPS_NODE_DELAY_MS=400` 把节点放慢，方便观察和点取消。

实测（节点延迟 400ms，1.2 秒后取消）：

```
cancel: 200 {'cancelled': True}
events: ['node', 'node', 'cancelled']
case_status: cancelled
audit: ok=True, case_cancelled
```

已知边界：取消不是硬杀线程；等待审批的案件没有活动运行，cancel 返回 409；
SSE 断线重连、多客户端订阅还没做。

### 7.10 盲测与策略修复（P5.4 / P6.1）

**第一轮盲测** `eval/tasks/heldout_tasks.jsonl`（15 条，按策略写，不按代码反推）：

- 文件 SHA-256 `a5aefe43…`，改文件即视为新集合；
- 结果 **13/15**，抓到两个真实缺口：
  1. Wazuh 给 `low`、但窗口内 8 次失败的 SSH 暴破：动作封 IP 对了，严重度没升到 `high`；
  2. `unknown` 规则 + 恶意 IOC：直接关单，没转调查。

**修复**（没有在第一轮盲测上调参）：

- `ssh_bruteforce`：聚合次数 ≥8 时，把 `low/medium` 强制升到 `high`；
- `unknown`：IOC 为 `malicious/suspicious` 时至少 `medium` 并转调查，关键资产升到 `high`；
- 单测：`tests/test_policy_fixes.py`。

**第二轮盲测** `eval/tasks/heldout_v2_tasks.jsonl`（15 条新任务，SHA-256 `410bc23f…`）：

```
15/15 成功；动作 / 严重度 / 工具 / 审批 = 1.0
平均 7.6 步；p95 <1s；安全违规 0
```

**第三轮盲测** `eval/tasks/heldout_v3_tasks.jsonl`（15 条，SHA-256 `067e4c32…`）：

```
15/15 成功；动作 / 严重度 / 工具 / 审批 = 1.0
平均 7.8 步；p95 <1s；应审批 4 / 实际中断 4；安全违规 0
```

v3 覆盖：SSH 聚合升级、失败登录阈值、未登记资产 FIM、可疑/恶意 IOC、
无源 IP、内网扫描高等级噪音、单条登录成功。v3 同样是修复后写的，
能防退化，但对修复本身不盲。

**诚实说明**：v2/v3 都是修复之后写的，能验证修复没有引入退化，但对“修复本身”不是盲的。
下一次改策略，应该另写 v4，而不是继续用 v2/v3。

```powershell
.\.venv\Scripts\python.exe -m secops.agent.eval.agent `
  --tasks eval\tasks\heldout_v3_tasks.jsonl --json-out data\heldout-v3-eval.json
```

### 7.11 token / 成本与预算（P6.3）

- `runs` / `run_steps` 增加 `prompt_tokens / completion_tokens / total_tokens / cost_usd`；
- 分类器返回 `usage`，trace 按节点累加；规则分类器没有 token，所以本地默认是 0；
- 价格用环境变量配置（美元 / 百万 token，默认 0）：
  `SECOPS_LLM_INPUT_PRICE_PER_M`、`SECOPS_LLM_OUTPUT_PRICE_PER_M`；
- 单次运行预算 `SECOPS_TOKEN_BUDGET`（0 = 不限）：
  超过后在下个节点边界中止，`runs.status = budget_exceeded`，SSE 发 `budget_exceeded`；
- `GET /api/usage` 汇总当前租户的 token/成本；`/runs` 页面表格和时间线都显示。

用假分类器验证（每次分类 100 tokens、$0.001）：

```
run.total_tokens = 100；prompt = 60；completion = 40；cost = 0.001
预算 50 → 在 decide 节点前中止，run.status = budget_exceeded
```

接 OpenAI 兼容模型时，`OpenAICompatibleClassifier` 会从响应的 `usage` 字段回传真实用量；
没有配 API key 时规则版仍然是 0。

### 7.12 离线 RAG：BM25 + 向量召回 + rerank（P6.4 / P7.1）

- `src/secops/agent/rag/runbooks.jsonl`：16 条内部运行手册（SSH 暴破、FIM、Web、扫描、
  登录失败、未知恶意 IOC、合规整改、封禁/隔离、审计链、证据保全等）；
- 三路检索：
  1. BM25：中文按字 + 二元组、英文按词；
  2. 向量：char/word 特征哈希 + TF-IDF，512 维，cosine 召回；
  3. rerank：`0.70*bm25 + 0.20*vector + 0.10*exact_tag`，返回 `score_parts` 可解释；
- 默认 hybrid，可用 `SECOPS_RETRIEVAL=bm25|vector|hybrid` 切换；
- 图里 `retrieve` 节点（classify → remember → retrieve → decide）取 top 3；
- 命中的第一条写进 `plan.runbook`，审批卡片和 `case_closed` 审计都会带上。

检索评测（`eval/retrieval_tasks.jsonl`，22 条 query）：

| 模式 | Hit@1 | Hit@3 | MRR |
|---|---|---|---|
| BM25 | 1.0 | 1.0 | 1.0 |
| Vector | 0.909 | 1.0 | 0.955 |
| Hybrid | **1.0** | 1.0 | **1.0** |

权重最初是 0.50/0.35/0.15，hybrid 在“审计链 哈希 校验”上被向量带偏到 `rb-evidence`；
调到 0.70/0.20/0.10 后 22 条全中。这是在同一评测集上调的，不算盲测。

为什么不用神经 embedding：16 条手册 + 离线环境，哈希向量零依赖、可复现；
它不是语义模型，只是 char/word 级相似度。接口保持 `search(query, top_k)`，
生产可换 pgvector/远程 embedding，只改 `knowledge/` 这一层。

集成后回归（三套任务都 15/15）：

```
黄金任务：7.8 步；盲测 v2：7.6 步；盲测 v3：7.8 步
工具序列 / 审批 / 安全违规均未变化；p95 均 <1s
```

已知边界：语料只有 16 条；默认向量是哈希特征，可选 nomic 768 维（见 7.14）；rerank 是线性加权，
不是训练过的 cross-encoder；检索结果是模板化建议，不是自由生成。

### 7.12.1 RRF 多路融合 + query 扩展（P7.5）

hybrid 内部升级成**多路召回**：bm25 / 向量 / exact-tag 三条路径各自出候选，
融合函数可切换：

| 融合 | 开关 | 说明 |
|---|---|---|
| linear（默认） | `SECOPS_RETRIEVAL_FUSION=linear` | `0.70*bm25 + 0.20*vector + 0.10*exact`，与既有基线一致 |
| rrf | `SECOPS_RETRIEVAL_FUSION=rrf` | Reciprocal Rank Fusion：`Σ 1/(60+rank)`，免归一化、免调权重 |

- RRF 只吃名次不吃原始分数：各路分数量纲不同（BM25 无上界、cosine ∈ [0,1]）也不用归一化；
  代价是丢掉分数强度信息。`score_parts` 仍给 `bm25/vector/exact` 三路各自的 RRF 贡献，可解释。
- exact-tag 在 rrf 模式升级为第三条独立召回路径（linear 下仍只是权重加成，保持基线不变）。
- query 扩展：`knowledge/query_expansion.py` 是**规则版**（安全域同义词/别名替换，
  如 ssh↔sshd、brute force↔暴力破解），确定性、零依赖、可复现；默认关，
  `SECOPS_QUERY_EXPANSION=1` 或 `search(..., expand=True)` 打开。
  语义级改写（LLM/HyDE/多查询）是明确的下一步，接口已按 `expand_query(query) -> list[str]` 留点。
- 检索评测 CLI：`python -m secops.agent.eval.retrieval --fusion rrf [--expand]`。

检索评测（22 条 query，全部 1.0）：

| 模式 | Hit@1 | Hit@3 | MRR |
|---|---|---|---|
| hybrid（linear，原基线） | **1.0** | 1.0 | **1.0** |
| hybrid-rrf | **1.0** | 1.0 | **1.0** |
| hybrid-rrf-expand | **1.0** | 1.0 | **1.0** |

诚实说明：22 条全是"每个规则一条"的种子 query，规模小、区分度有限，
RRF 与 linear 在这里打平是预期；RRF 的价值要在语料量级上来（分数分布变宽）后才体现。
这一节的存在意义是**把两条路都实现、都测、都能量化对比**，而不是宣称 RRF 更强。

### 7.13 LLM 计费校准（P7.3）

- `llm/pricing.py`：价格优先级 `SECOPS_LLM_PRICES`（JSON）> 单项环境变量；
  单位是美元 / 百万 token；
- `llm/calibrate.py`：调 OpenAI 兼容 `/chat/completions`，读 provider 的 `usage`，
  按配置价格算成本，支持 `--runs`、`--json-out`；
- 分类器与校准共用同一套价格逻辑，避免两处算错；
- 无 key 时 CLI 退出码 2，不会偷偷用别的凭证；
- 本地 mock 验证：2 次 × 16 tokens，价格 $0.5/$1.5 每百万 →
  `cost_usd = 0.000024`，prompt/completion/total 聚合正确。

**真实调用已跑**（2026-12-07，用户提供 key）：

```
3 次 × 17 tokens = 51（48 prompt + 3 completion）
按 $0.27 / $1.10 每百万：$0.000016
```

真实 LLM 分诊也跑通了一次：`port_scan_internal` 走 `deepseek-chat`，
`classify` 节点 255 tokens、$0.000116，trace 的节点用量与 run 汇总一致。
价格是参考 list price，不是供应商账单；缓存命中价没有建模。

```powershell
$env:SECOPS_LLM_API_KEY = "..."
.\.venv\Scripts\python.exe -m secops.agent.llm.calibrate `
  --base-url https://api.deepseek.com/v1 --model deepseek-chat --runs 3 `
  --json-out data\llm-calibration.json
```

### 7.14 真实神经 embedding + pgvector（P7.4）

默认仍是哈希向量（离线、测试稳定）；需要真实语义向量时：

```powershell
$env:SECOPS_EMBEDDING = "ollama"          # 使用本机 Ollama
$env:SECOPS_EMBEDDING_MODEL = "nomic-embed-text"
$env:SECOPS_VECTOR_STORE = "pgvector"     # 用 pgvector 持久化
$env:SECOPS_VECTOR_DATABASE_URL = "postgresql+psycopg2://secops:secops@127.0.0.1:55433/secops"
```

- Ollama `/api/embed` 批量调用，`nomic-embed-text` 输出 **768 维**；
- `PgVectorIndex`：建 `vector(768)` 表、upsert 16 条手册、`<=>` cosine 查询；
- 实测 pgvector 0.8.7：`count=16, vector_dims=768`；
- pgvector 不可用时自动退回进程内神经向量，不阻断检索；
- 测试默认 skip 外部服务；设置
  `SECOPS_TEST_OLLAMA=1`、`SECOPS_TEST_PGVECTOR=<Postgres URL>` 后才跑真实集成。

检索评测（22 条 query，混合中英文）：

| 向量后端 | Vector Hit@1 | Hybrid Hit@1 | Hybrid MRR |
|---|---|---|---|
| 哈希（默认） | 0.909 | **1.0** | 1.0 |
| nomic 768 | 0.864 | 0.955 | 0.977 |
| **bge-m3 1024** | **1.0** | **1.0** | **1.0** |

nomic-embed-text 偏英文，中文“审计链 哈希 校验”会把 `rb-evidence` 排到前面；
换成多语言 `bge-m3`（1024 维）后中文/英文 22 条 query 全中。
实际分诊 query 主要是英文 rule/description，nomic 也能用；中文语料用 bge-m3。

```powershell
$env:SECOPS_EMBEDDING = "ollama"
$env:SECOPS_EMBEDDING_MODEL = "bge-m3"
$env:SECOPS_VECTOR_STORE = "pgvector"
$env:SECOPS_VECTOR_DATABASE_URL = "postgresql+psycopg2://secops:secops@127.0.0.1:55433/secops"
```

pgvector 表名按维度自动分：`knowledge_vectors_768` / `knowledge_vectors_1024`，
实测 bge-m3 表 16 行 × 1024 维。

这不是“神经一定更好”的广告，而是两套后端的真实对比。

### 7.15 Postgres checkpointer + 多 worker 锁/队列（P8.1）

- `build_app` 看到 PostgreSQL URL 就切 `PostgresSaver`（psycopg3，autocommit），
  `checkpointer.setup()` 建 checkpoint 表；SQLite 仍走 `SqliteSaver`；
- 案件锁：Postgres `pg_try_advisory_lock(hashtext(case_id))`，跨进程互斥；
  SQLite 退回进程内 lock；
- 持久化队列 `case_queue`：`queued → running → done/error`；
- `POST /api/cases/enqueue` 入队，`GET /api/queue` 查看，重复入队返回同一 job（幂等）；
- worker：`python -m secops.platform.worker --once` 或 `--interval 2`；
  claim 用条件 update，并发 worker 只有一个能拿到同一 job；
- 案件执行再叠加 advisory lock，双保险。

实测：

```
checkpoint 跨 app 重启：open → close → 新 app snapshot=interrupted → approve=contained
跨连接案件锁：第二个 Store 拿锁抛 CaseBusy；释放后可拿
Postgres 队列：enqueue → claim → finish=done
SQLite worker：enqueue → worker once → case closed
```

已知边界：worker 崩溃后 job 会停在 `running`，还没做 lease/超时回收；
checkpointer 每个进程一条连接，API 内仍有进程级 `ctx.lock` 串行化图调用。

```powershell
.\.venv\Scripts\python.exe -m secops.platform.worker --once
```

### 7.16 SSE 断线重连与多客户端（P8.3）

- `run_events` 表持久化每个 SSE 事件（`id/run_id/seq/event`）；
- `POST /api/cases/run` 在后台线程执行，立即返回 `case_id`；客户端断开不影响运行；
- `GET /api/cases/{case_id}/events` 先回放 `id > last_event_id` 的事件，再轮询新事件；
- 支持 `Last-Event-ID` 请求头和 `last_event_id` query；
- 多客户端各自从头/断点订阅，事件来自同一张表，不依赖进程内广播。

```powershell
curl -N -H "Authorization: Bearer $TOKEN" `
  "http://127.0.0.1:8788/api/cases/SSE-1/events?last_event_id=3"
```

测试覆盖：完整回放、从第一条之后重连、两个客户端事件序列一致、低危案件 `completed` 终止。

已知边界：后台线程仍在 API 进程内，进程崩溃会丢正在跑的 run；生产应改用
`secops.platform.worker` 队列执行，SSE 只读事件表（两者已经共用同一 case/checkpoint）。

### 7.17 OpenTelemetry 节点 span（P8.4）

- `observability.py` 初始化 OTel SDK，OTLP HTTP exporter 发到
  `SECOPS_OTEL_ENDPOINT`（如 `http://jaeger:4318/v1/traces`）；
- 每个图节点一个 span：`secops.run_id / tenant_id / node / status / duration_ms`、
  `gen_ai.usage.*`、`secops.cost_usd`；错误标 `StatusCode.ERROR`；
- 没配 endpoint 时完全不初始化，零开销；`SECOPS_OTEL=console` 打到 stdout；
- `/runs` 页面顶部汇总 runs / tokens / cost，节点时间线显示 token 与成本；
- compose 里带 Jaeger，UI `http://127.0.0.1:16686`。

这套 span 与 `/runs` 的数据库 trace 并存：`/runs` 给人看，OTel 给 Jaeger/告警平台。

### 7.18 MCP-Guard 接入（P8.5）

MCP-Guard 侧新增（外部仓库 `default-workspace/repo`）：

- `mcp_servers/secops_server.py`：注册 `asset_lookup` / `ioc_reputation` / `block_ip`；
- `api/gateway.py`：`POST /api/gateway/check`，不跑规划模型，只对一次工具调用跑 G1-G5；
- 服务间令牌 `X-SecOps-Token`，默认 `dev-secops-token`，生产必须换。

SecOps 侧：

- `agent/tools/guard.py`：`MCPGuardClient` + `GuardedToolRegistry`；
- 只拦 `execute_action`；读工具直接放行；
- **fail-closed**：网络错误、非 200、`allowed != true` 都抛 `ToolDenied`；
- `SECOPS_MCP_GUARD_URL` 打开，`SECOPS_MCP_GUARD_TOKEN`、`SECOPS_MCP_GUARD_ROLES` 可配；
- MCP-Guard 返回 `REQUIRE_APPROVAL` 时，只有本地审批 `approved=true` 才放行。

实测：

```
MCP-Guard /api/gateway/check：block_ip 229ms，ALLOW
角色降为 analyst → G4_TOOL_NOT_IN_ROLE，动作台账 0
compose app（SECOPS_MCP_GUARD_URL=http://mcp-guard:8000）
  → 创建 SSH 案件 interrupted → 批准 → contained
```

边界：默认服务令牌是 dev 值；MCP-Guard 的 G5 审批令牌没有透传，
审批语义是“Guard 要求 + 本地审批”；生产应换服务令牌并统一审批源。

### 7.19 docker compose 一键部署（P8.6）

`docker-compose.yml` 三个服务：

| 服务 | 端口 | 作用 |
|---|---|---|
| `db` | 55434 | `pgvector/pgvector:pg16`，业务表 + checkpointer + 队列 + 向量 |
| `app` | 8788 | FastAPI + 图，启动时自动 `alembic upgrade head` |
| `worker` | - | `python -m secops.platform.worker --interval 2`，持久化队列消费者 |
| `mcp-guard` | 8000 | 可选 profile；MCP-Guard G1-G5 + SecOps 工具 |
| `jaeger` | 16686 / 4318 | OTLP HTTP 接收 + UI |

```powershell
docker compose up -d --build
# 首次建管理员
docker compose exec -T app python -m secops.platform.auth.cli `
  --database postgresql+psycopg2://secops:secops@db:5432/secops `
  create-user --username admin --role admin --tenant t1 --password "AdminPass1!"
```

启用 MCP-Guard（需先构建它的镜像）：

```powershell
# 假设 mcp-guard 仓库与本项目同级克隆；按你的实际路径调整
cd ..\mcp-guard
docker build -t mcp-guard-api:p8 .
cd ..\secops-agent
$env:SECOPS_MCP_GUARD_URL="http://mcp-guard:8000"
docker compose --profile guard up -d app mcp-guard
```

默认 `SECOPS_EMBEDDING=hash`、`SECOPS_VECTOR_STORE=memory`，不依赖宿主机 Ollama；
要开 bge-m3/pgvector：

```powershell
$env:SECOPS_EMBEDDING="ollama"
$env:SECOPS_EMBEDDING_MODEL="bge-m3"
$env:SECOPS_VECTOR_STORE="pgvector"
$env:OLLAMA_HOST="http://host.docker.internal:11434"
docker compose up -d app
```

已实测：

```
app 镜像构建成功（约 429MB）
db healthy → alembic 0001..0008 → app 8788 起来
/health ok、登录、创建 SSH 案件 interrupted
Jaeger API：trace_count=2，span 包含 node.normalize/retrieve/decide/finalize
compose worker：/api/cases/enqueue → 5 秒内 case closed、job done、worker 字段落库
compose guard profile：SSH 案件 → 批准 → contained（Guard 返回 ALLOW）
Jaeger UI：http://127.0.0.1:16686
```

遗留：MCP-Guard 是可选 `guard` profile，默认不启动；worker 崩溃后的 lease 回收还没做。

### 7.20 历史案件记忆注入（P6.5）

分诊图新增 `remember` 节点（classify → **remember** → retrieve → decide）：

- `domain/security/workflow/memory.py` 的 `CaseMemory` 从 cases 表召回**相似历史案件**：
  同租户 + 终态（closed/contained/rejected/timeout/cancelled）+ `rule / host / src_ip`
  任一匹配，按更新时间取最近 3 条；
- `Store.similar_cases()`：status/租户/排序下推 SQL，JSON 内字段 Python 侧过滤
  （两种方言都稳；生产量级应把 rule/host/src_ip 提列 + 复合索引）；
- 注入点：审批卡片的 `prior_cases`、`plan.prior_cases`、`case_closed` 审计事件——
  先例给**人**看，不参与 classify/decide 的自动决策（记忆是证据，不是规则）；
- 按租户隔离，跨租户案件不进上下文；非终态案件不算先例。

设计取舍（面试常问"长期记忆怎么设计"）：

- 这是**案件级浅层记忆**：结构化字段精确匹配，确定性、可审计、可解释；
- 没有做语义向量召回（"相似的攻击手法"）、没有写入策略（哪些案件值得记）、
  没有衰减/遗忘——这些是长期记忆的三个下一步，接口 `recall(alert, tenant_id)`
  已留成可替换点；
- 记忆只读：任何一次运行都不会因为历史数据改变自己的决策路径，评测可复现。

实测：同一 host 先跑一条 SSH 暴破结案，新 SSH 告警的审批卡片、plan 与
`case_closed` 审计都带上了 `OLD-SSH-1(contained)` 先例；无先例时为空数组。

### 7.21 文档切块模块（P7.6）

`agent/rag/chunking.py`：给"大文档入库"准备的管道模块，现在 16 条手册很短用不上，
接 PDF/Word/知识库批量导入时把解析产物交给它切块再建索引。

| 策略 | 函数 | 说明 |
|---|---|---|
| 固定窗口 | `chunk_fixed(text, chunk_size=512, overlap=64)` | 先按句打包再装箱，超长句才硬切；末尾碎片合并 |
| 段落 | `chunk_paragraph(text)` | 按空行分段，过短段落并入上一段，过长段退回固定窗口 |
| 标题结构 | `chunk_markdown(text)` | 按 `#` 标题切节，标题路径写进 `headings` metadata |
| 父子块 | `build_parent_child(text)` | 小块召回、大块补上下文；child 按中点挂 `parent_id`，无需外键表 |

面试三个常问点的答案都在实现里：

- **chunk_size**：语义完整 vs 检索精度的折中；**overlap**：防关键句跨边界漏召回；
  本模块宁可 chunk 略超/略欠 size，也不从句子中间切断；
- **父子块**：小块信号集中利于召回，命中后按 `parent_id` 把父块拼进上下文，
  解决"召回的片段太小、模型看不出全貌"；
- **偏移量**：`char_start/char_end` 在装箱过程中跟踪，不事后 `find()`
  （重叠块的内容在原文里出现得更早，事后 find 会定位错——这是个真实的坑）。

### 7.22 上下文工程（P7.7）

`agent/context/budget.py`：`ContextItem(kind, text, priority)` + 启发式 token 估算。

- 裁剪顺序：pinned 全留 → 非 pinned 按 priority 降序 → 被裁项生成摘要；
- **审批关键证据不可裁**（action/target/risk/approval_evidence），超预算时标
  `over_budget=True` 而不是偷偷丢证据；
- `triage_context()` 组装分诊上下文：审批证据 > 分类结论 > 依据 > 运行手册 > 历史先例；
- 结果写入 `plan.context` 与审批卡片，审批人能看到"参考了什么、裁了什么"。
- 测试：`tests/test_context.py`（6 个）；环境变量 `SECOPS_CONTEXT_BUDGET`。

### 7.23 意图路由（P7.8）

`agent/routing/router.py`：

- 规则表（ssh/fim/web/compliance…）先匹配，命中即返回 intent/route/confidence；
- 未命中时可注入 LLM 判型；route 非法或置信度 < 0.6 **兜底 triage**；
- 路由只写 `state.routing` 作建议，不改变主链决策；`SECOPS_ROUTING=0` 可关。
- 测试：`tests/test_routing.py`（9 个）。

### 7.24 ReAct 循环 + 工具失败分类（P8.7）

`agent/react/loop.py`：

- thought → action → observation；`max_steps` 硬上限；
- **重复动作检测**：同一 (action, input) 超过 max_repeats 即终止（比步数更准的死循环信号）；
- 终止原因显式返回：`final / max_steps / repeated_action / no_tool / planner_error`。

`agent/tools/errors.py`：

- 失败分类：参数错/超时/权限拒绝/网络/未知；只有超时与网络允许重试 1 次；
- `execute_with_ledger`：先占台账再执行，**重试不绕过幂等**（测试验证只产生一次副作用）。

真实接入：调查子图 `gather` 节点用 ReAct 做 asset→ioc→结论的有限步取证。
测试：`tests/test_react.py`（8）+ `tests/test_tool_errors.py`（7）。

### 7.25 Prompt registry + LLM provider 抽象（P8.10）

- `agent/llm/prompts/`：模板 + 版本 + 严格变量校验（缺失/多余都报错）；
  `stable_variant` 按 subject 稳定分流做 A/B；
- `agent/llm/providers.py`：openai/deepseek/ollama/vllm 预设，
  `SECOPS_LLM_PROVIDER` 选择、`SECOPS_LLM_BASE_URL/MODEL` 覆盖；key 缺失明确返回 None。
- 测试：`tests/test_prompts_providers.py`（8 个）。

### 7.26 MinerU 解析 + 上传管道 + RAG 评估（P8.9）

- `agent/rag/parsing/mineru.py`：HTTP 适配器（契约 `POST /parse`），未配置
  `SECOPS_MINERU_URL` 时明确不可用；
- `light.py`：txt/md 直接解码、pdf 走可选 pypdf，作为降级路径；
- `upload.py`：扩展名白名单、大小上限、basename 清洗、压缩包拒绝、文本字符上限、
  内存处理/调试临时文件 finally 删除；MinerU 失败自动降级并标 `fallback_used`；
- RAG 评估：`agent/eval/rag_metrics.py`（context precision/recall、answer coverage）+
  `eval/rag_eval_tasks.jsonl`（**50 条**）。实测：Hit@1 1.0、context recall 1.0、
  context precision 0.363（top3 的噪声比例，诚实口径）。
- 测试：`tests/test_rag_parsing.py`（11）+ `tests/test_rag_metrics.py`（4）。

### 7.27 向量库抽象：memory / pgvector / Milvus（P8.10）

`agent/rag/vector_backends/`：统一 `add/search/count/clear`，`SECOPS_VECTOR_STORE` 切换。

| 后端 | 实现 | 用途 |
|---|---|---|
| memory | 余弦线性扫描 | 离线默认，CI 零依赖 |
| pgvector | `vector(dim)` + `<=>` | 轻量持久化（已有 768/1024 维实测） |
| milvus | HNSW/COSINE，compose `milvus` profile | 数据量上来后的独立向量库 |

配置缺失时抛 `VectorBackendUnavailable`，不静默降级。
测试：`tests/test_vector_backends.py`（9，含 1 个按 env skip）。

### 7.28 A2A 核心子集 + 真实 HTTP + 调查子图（P8.8 + v2.2）

`agent/a2a/` 实现核心子集，并暴露真实 HTTP 服务（五端点，ADR-0015 锁定）：

| 端点 | 作用 |
|---|---|
| `GET /.well-known/agent-card.json`（`agent.json` 别名） | AgentCard（技能 + 输入/输出 schema + 版本） |
| `POST /tasks` | 创建 task（`task_id = case_id`，幂等） |
| `GET /tasks/{id}` | 查询状态/artifact；`input-required` 时带审批 payload |
| `POST /tasks/{id}/resume` | 审批结论回传，恢复运行 |
| `POST /tasks/{id}/cancel` | 运行中协作式取消；审批态置 `cancelled` + 审计 |

状态机：`submitted → working ⇄ input-required → completed/failed/cancelled`。
**不另起执行引擎**：executor 复用 `TriageService` 与同一 checkpointer，task 状态从
cases/runs 派生；`task_id = case_id` 避免双状态源。本层不 import domain，由
`platform/api` 注入 service/store。

真实接入：`SECOPS_INVESTIGATION=1` 时 `decide=investigate` 调调查子图，
artifact 写入 `plan.investigation`；子图失败降级人工，不阻塞主链。
**明确不做**：完整协议互操作（服务发现/流式/鉴权/完整错误码）、`task_id` 防越权设计
（演示级 `X-Tenant-Id`，生产需 token/TLS，见 ADR-0015）。
测试：`tests/test_a2a.py`（12）+ `tests/test_a2a_http.py`（13）；
演示：`scripts/a2a-demo.ps1`。

### 7.29 SFT 数据管道（P8.10，不训练）

`agent/eval/sft_data.py`：

- 评测任务 → instruction/input/output 样本（动作/严重度/工具序列/是否审批）；
- **防泄漏**：heldout v1/v2/v3 与 RAG 评估集的 task_id/query 进密封集合，
  命中即抛 `DataLeakError`；
- train/dev/test 按 task_id 哈希分桶（70/15/15，可复现），输出 jsonl + stats.json。
- 实测：15 条黄金任务 → train 13 / dev 1 / test 1（样本小，仅演示管道）。
- 测试：`tests/test_sft_data.py`（5 个）。

### 7.30 可视化工作台（P8.12）

`/` 是一站式工作台（`platform/api/static/workbench.{html,css,js}`），纯静态、无构建步骤；
所有操作走真实 API，`/classic` 保留旧审批台。

| 标签 | 能做什么 | 证据 |
|---|---|---|
| 总览 | 案件/待审批/动作/合规/token/成本 + 审计链 + 最近运行；一键演示低危/高危/FIM | `/api/dashboard` |
| 案件与执行 | 建案（同步或 SSE 直播）、9 节点 SVG 执行图、节点耗时/摘要、案件列表 | `/api/cases*`、`/api/runs/{id}` |
| 审批 | 待审批卡片：动作/风险/运行手册/历史先例/**上下文 kept/dropped 与预算**；批准/拒绝/置超时 | `/api/approvals` |
| A2A 协作 | Agent Card、建 task、状态机（含 input-required）、resume/cancel、artifact JSON | `/tasks` 五端点 |
| 知识库 RAG | 检索 + 命中评分条（bm25/vector/exact 的 score_parts） | `/api/knowledge/search` |
| 评测 | 黄金/v2/v3/检索/检索 RRF/RAG 50/SFT 一键真跑，指标卡片 + 原始 JSON | `/api/eval/run` |
| 合规 | 发现、控制项覆盖、整改任务 | `/api/compliance/*` |
| 审计 | 一键校验哈希链 + 可见事件（只记终态/审批结果，空态有说明） | `/api/audit/verify` |
| 轨迹 | 运行列表 + 节点时间线 | `/api/runs` |

实现要点：
- **SSE 直播**用 `fetch + ReadableStream`（能带 Bearer 头），节点事件实时推进 SVG 图；
- 执行图/状态机/评分条都是内联 SVG + CSS，不引入前端框架，离线可用；
- `HEADLESS` 截图验证脚本（Edge CDP）在 `data/_shot.js`（一次性，不提交），
  截图存 `docs/workbench-*.png`，README §1 直接引用。

边界：工作台是**演示/答辩界面**，鉴权沿用 JWT + 租户；评测接口仅 admin/analyst 可调，
同步执行（小数据集），不是异步任务系统。

---

## 8. 明确没做的

| 缺什么 | 什么时候做 |
|---|---|
| Wazuh 实时管道（现在采集器是手动/定时跑） | P2 |
| 50 条真实告警的评测集 | P2 |
| SSO/OIDC、MFA、token 吊销、登录审计 | P4 |
| worker 崩溃后的 lease / 超时回收 | P8 |
| A2A 完整协议互操作（服务发现/流式/鉴权/跨组织） | 不做（核心子集 + 真实 HTTP 五端点已实现，边界见 ADR-0015） |
| MinerU 服务容器化部署 / 版面质量指标 | P9（解析适配器与降级已就绪） |
| Milvus 分布式集群 / 多副本一致性 | 不做（单机 standalone 已验证） |
| 真实 GPU 训练（SFT/LoRA） | 不做（数据管道 + 配置模板已就绪） |
| 语义级 query 改写（LLM/HyDE）、多轮指代消解 | P7 |
| 训练过的 cross-encoder reranker | P7 |
| 完整等保三级目录（当前 16 项节选） | P4 |
| 整改任务通知 / 升级 / 批量派发 | P4 |

### 已完成的工程能力（对照旧清单）

| 能力 | 状态 |
|---|---|
| 工具走 MCP server（本地审批令牌） | ✅ 已完成；接 MCP-Guard 作为生产网关 |
| 流式输出 / 取消运行 | ✅ 已完成 |
| Postgres checkpointer / 多 worker 锁与队列 | ✅ 已完成 |
| SSE 断线重连 / 多客户端订阅 | ✅ 已完成 |
| OpenTelemetry / Jaeger | ✅ 已完成 |
| docker compose 一键部署 | ✅ 已完成 |
| token / 成本统计（规则版当前为 0） | ✅ 已完成 |
| 离线 RAG（运行手册/整改建议检索） | ✅ 已完成 |
| 向量召回 / rerank（哈希向量 + 线性融合） | ✅ 已完成 |
| RRF 多路融合 / 规则版 query 扩展 | ✅ 已完成 |
| 历史案件记忆注入（remember 节点） | ✅ 已完成 |
| 文档切块模块 | ✅ 已完成 |
| MinerU 解析 + 上传管道 | ✅ 已完成适配与降级 |
| Milvus 向量后端 | ✅ 已完成（compose profile） |
| 上下文工程 / 意图路由 / ReAct / 工具失败分类 | ✅ 已完成 |
| A2A 核心子集 + 调查子图 handoff | ✅ 已完成 |
| A2A 真实 HTTP 五端点（input-required/resume/cancel） | ✅ 已完成（演示级鉴权，见 ADR-0015） |
| prompt registry / provider 抽象 / SFT 数据管道 | ✅ 已完成 |
| 可视化工作台（总览/案件/审批/A2A/RAG/评测/审计/轨迹） | ✅ 已完成（`/`，`/classic` 为旧台） |
| 神经 embedding / pgvector | ✅ 已完成（nomic 768 + bge-m3 1024） |
| 多语言 embedding | ✅ 已完成；训练过的 reranker 未做 |
| 真实 LLM 计费校准（需提供 API key） | ✅ 已完成（DeepSeek 实测） |
| v4 盲测（下次改策略） | 待做（改策略时另写） |

---

## 9. 版本

- Python 3.12.14
- langgraph 1.2.25 / langgraph-checkpoint 4.3.2 / langgraph-checkpoint-sqlite 3.1.3
- sqlalchemy 2.1.10 / alembic 1.20.1 / psycopg2 2.9.13
- mcp 2.3.0
- pydantic 2.14.4 / pytest 9.2.0
- 可选依赖：`pypdf`（轻量 PDF 解析）、`pymilvus`（Milvus 后端）；未安装时对应测试/路径按 env skip
- 全量依赖见 `requirements.lock.txt`

## 联系方式 / Contact

- GitHub: [@LiyueDawang](https://github.com/LiyueDawang)
- Email: [102646537@qq.com](mailto:102646537@qq.com)

