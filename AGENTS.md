# secops-agent 项目教训（环境/流程类，跨会话复用）

只记"踩过、可复用"的结论，不写流水账。事实类（架构/数字）以 README / docs/acceptance 为准。

## 代码约定
- 代码要求**详细规范注释**（便于人工检查）：模块 docstring 写"是什么 + 为什么这样设计 + 边界/代价"；每个函数/类带 docstring（含参数语义、返回结构、异常）；非显然逻辑（算法、阈值、魔数、workaround、历史坑）必须有行内注释；命名对齐现有代码（`_` 前缀私有、dict 结果统一 `score_parts` 等）；注释用中文。
- **核心 12 文件清单**（注释优先、面试必读；迁移时注释跟随文件，不重写）：
  1. `src/secops/platform/api/app.py`（审批台/SSE/装配）
  2. `src/secops/platform/store.py`（cases/ledger/audit/queue）
  3. `src/secops/platform/audit.py`（哈希链）
  4. `src/secops/agent/runtime/port.py`（AgentRuntime 协议）
  5. `src/secops/agent/runtime/langgraph_runtime.py`（图适配器）
  6. `src/secops/domain/security/workflow/nodes.py`（九节点）
  7. `src/secops/domain/security/workflow/graph.py`（图装配/条件边）
  8. `src/secops/agent/tools/registry.py`（MCP 注册/幂等/令牌）
  9. `src/secops/agent/tools/approval.py`（HMAC 审批令牌）
  10. `src/secops/agent/tools/client.py`（stdio 客户端）
  11. `src/secops/agent/tools/guard.py`（Guard 适配/fail-closed）
  12. `src/secops/platform/worker.py`（队列 worker）
- 修改任何图节点/状态字段时，同步检查：state.py 字段注释、nodes.py 节点 docstring、graph.py 边注释、README §2/§3/§4/§7 对应小节、interview-agent.md 与面试题对照表.md 里的引用。
- **依赖方向检查**：`python scripts/check_layering.py` 按 AST **直接 import** 判定，不追传递依赖；`agent/`、`platform/` 不得直接 import `domain/`，装配根是唯一白名单；0 违规才算过。

## 分层与重构（本次踩坑）
- 迁移模块除了 import，还要改**字符串引用**：`python -m secops...` 子进程参数、Dockerfile/compose/scripts、`alembic.ini script_location`、`pyproject package-data`。漏改的表现是"测试全绿但启动挂"——本次 `tools_server`、`create-user.cmd`、alembic 路径都踩过。
- 迁移脚本解析 `__init__.py` 的相对 import 时，**不能按普通模块 rsplit 掉一级**（会把 `from .graph` 解析成 `secops.agents.graph`）；先处理包自身，再跑全量。
- `git reset --hard` 会连同**未提交的迁移脚本修复**一起回滚；先 commit 迁移工具，再 reset/重跑。一次性迁移脚本用完删除。
- 纯数据型 domain 依赖（等保 catalog/map_control）用**装配根注入**：`Store(control_catalog=..., control_mapper=...)`，不要 platform import domain。
- `tools_server.py` 属于 `domain/security/tools`（依赖 fixtures），`agent/tools` 只放网关；A2A executor 只做适配（`task_id = case_id`、状态从 cases/runs 派生、复用同一 runtime/checkpointer），**不另起执行引擎、不建第二张任务表**。

## 演示与脚本
- 演示用固定 ID 不可重复跑：首次 resume 后再次 create 会返回已完成任务、resume 会 409；A2A demo 已改成时间戳 ID，其他 demo 要么用唯一 ID 要么先 reset。
- A2A demo 会自己起停 API（8788）：先确认端口空闲；不要把 `SECOPS_DATABASE_URL` 留在当前窗口，否则 demo 与脚本用不同库。
- compose 的 db 端口是 **55434**，本地 `start-postgres.ps1` 是 **55432**；测试/演示别混用。
- `scripts/create-user.cmd` 不支持 `--database`（全局参数要在子命令前）；用 Postgres 时直接跑 `python -m secops.platform.auth.cli --database ... create-user ...`。
- 含中文的 `.ps1` 必须存 **UTF-8 BOM**（5.1 会按 ANSI 误读、字符串"未闭合"）；新写脚本后先在 5.1 下 `PSParser::Tokenize` 验证 `parse_errors=0`。
- UI 改动不要只看接口返回：用 Edge headless + CDP（`--headless=new --remote-debugging-port=9335`）注入 `localStorage.secops.token` 后截图，并收集 `Runtime.exceptionThrown`；截图存 `docs/workbench-*.png`。端口先做健康检查——本机 8790 被其它服务占用，返回的 `/health` 不是我们的（用 8899/9335）。
- 写前端前先用 TestClient 打印真实响应字段，不要按假设渲染：本次审计页"0 事件"其实是**哈希链只记终态/审批结果**，不是接口坏了；空态要写清语义。
- 静态页/JS 无构建：改完用 `node --check` 验语法；StaticFiles 直接读磁盘，CSS/JS 改动不需要重启 API。

## 测试与验收
- 加测试后必须**重新数**：`pytest --collect-only` 或 junitxml 汇总；不要按"新增 N 个"心算（本次按 225 写文档，实际 224），README/acceptance/对照表要一起改。
- `pytest -q` 在 9.2 全绿时不打印汇总行；用 `--junitxml` 后对 `testsuite` 求和（根节点没有 totals）。
- `SECOPS_TEST_POSTGRES` 设了但库没起是 **9 个失败不是跳过**；先起 Docker Desktop + `start-postgres.ps1`。
- `docker compose config --quiet` 是低成本的 compose 语法/变量校验；`up --build` 才是完整冒烟。
- 可选依赖 `pypdf` / `pymilvus` 缺失时对应测试/路径按 env skip，不算失败。

## 文档一致性
- 改路径/数字后 grep 扫旧引用（`src/secops/store.py`、`agents/triage`、`mcp_gateway`、`secops.auth` 等）和旧数字；本次对照表漏 4 处、`create-user.cmd` 漏 1 处，都是靠 grep 才找出来。
- 验收数字只写**实跑结果**，不写估算；改完代码/测试先跑再写文档。

## 环境
- 分层目录：`src/secops/agent`、`domain/security`、`platform`；改模块后跑 `python scripts/check_layering.py`。
- 可选能力开关（默认关闭/离线可用）：`SECOPS_CONTEXT_BUDGET`、`SECOPS_ROUTING=0`、`SECOPS_INVESTIGATION=1`、`SECOPS_MINERU_URL`、`SECOPS_VECTOR_STORE=milvus` + `SECOPS_MILVUS_URI`。
- 验收/基线命令与数字：`docs/acceptance-20261212.md`、`docs/baseline-2026-12-12.md`。
- 跑 `SECOPS_TEST_POSTGRES` 前必须起 Docker Desktop；Ollama 未启动时 embedding 测试按 env skip。
