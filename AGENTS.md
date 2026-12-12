# secops-agent 项目教训（环境类，跨会话复用）

只记"踩过、可复用"的结论，不写流水账。事实类（架构/数字）以 README 为准。

## 代码约定
- 代码要求**详细规范注释**（便于人工检查）：模块 docstring 写"是什么 + 为什么这样设计 + 边界/代价"；每个函数/类带 docstring（含参数语义、返回结构、异常）；非显然逻辑（算法、阈值、魔数、workaround、历史坑）必须有行内注释；命名对齐现有代码（`_` 前缀私有、dict 结果统一 `score_parts` 等）；注释用中文，与既有 docstring 风格一致。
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
- **依赖方向检查**：脚本按 AST **直接 import** 判定，不追传递依赖（避免 `platform/api -> app -> domain` 误报）；`agent/`、`platform/` 不得直接 import `domain/`，装配根是唯一白名单；规则变更同步写进脚本注释与本文件。

## 环境
- 分层目录：`src/secops/agent`、`domain/security`、`platform`；改模块后跑 `python scripts/check_layering.py`（AST 直接 import，0 违规才算过）。
- 新增可选能力开关（都默认关闭/离线可用）：`SECOPS_CONTEXT_BUDGET`（上下文预算）、`SECOPS_ROUTING=0`（关路由）、`SECOPS_INVESTIGATION=1`（A2A 调查 handoff）、`SECOPS_MINERU_URL`（MinerU 解析服务）、`SECOPS_VECTOR_STORE=milvus` + `SECOPS_MILVUS_URI`（Milvus 后端）。
- 可选依赖：`pypdf`（轻量 PDF 解析）、`pymilvus`（Milvus）；未安装时对应路径/测试按 env skip，不算失败。
- 验收命令与基线见 `docs/acceptance-20261212.md`、`docs/baseline-2026-12-12.md`。
- 含中文的 `.ps1` 若存成 **UTF-8 无 BOM**，Windows PowerShell 5.1 会按 ANSI 误读、字符串"未闭合"（ParserError: TerminatorExpectedAtEndOfString），PowerShell 7 却正常 → 存成 UTF-8 **带 BOM** 即可（`scripts\start-postgres.ps1` 已修，2026-12-09）。诊断：`[System.Management.Automation.PSParser]::Tokenize` 在 5.1 与 7 里各跑一遍看 parse_errors。
- 跑 `SECOPS_TEST_POSTGRES` 集成测试前必须先起 Docker Desktop（引擎未启动时 9 个 Postgres 测试全部 Connection refused 失败，而不是跳过）。
- Ollama 没启动时，nomic/bge/pgvector 相关测试按 env 自动 skip，不算失败。
- pytest 9.2 的 `-q` 全部通过时不打印 "N passed" 汇总行（只有进度条），数测试用 `pytest --collect-only -q` 每文件行。
