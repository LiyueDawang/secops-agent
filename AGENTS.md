# secops-agent 项目教训（环境类，跨会话复用）

只记"踩过、可复用"的结论，不写流水账。事实类（架构/数字）以 README 为准。

## 代码约定
- 代码要求**详细规范注释**（便于人工检查）：模块 docstring 写"是什么 + 为什么这样设计 + 边界/代价"；每个函数/类带 docstring（含参数语义、返回结构、异常）；非显然逻辑（算法、阈值、魔数、workaround、历史坑）必须有行内注释；命名对齐现有代码（`_` 前缀私有、dict 结果统一 `score_parts` 等）；注释用中文，与既有 docstring 风格一致。
- 修改任何图节点/状态字段时，同步检查：state.py 字段注释、nodes.py 节点 docstring、graph.py 边注释、README §2/§3/§4/§7 对应小节、interview-agent.md 与面试题对照表.md 里的引用。

## 环境
- 含中文的 `.ps1` 若存成 **UTF-8 无 BOM**，Windows PowerShell 5.1 会按 ANSI 误读、字符串"未闭合"（ParserError: TerminatorExpectedAtEndOfString），PowerShell 7 却正常 → 存成 UTF-8 **带 BOM** 即可（`scripts\start-postgres.ps1` 已修，2026-12-09）。诊断：`[System.Management.Automation.PSParser]::Tokenize` 在 5.1 与 7 里各跑一遍看 parse_errors。
- 跑 `SECOPS_TEST_POSTGRES` 集成测试前必须先起 Docker Desktop（引擎未启动时 9 个 Postgres 测试全部 Connection refused 失败，而不是跳过）。
- Ollama 没启动时，nomic/bge/pgvector 相关测试按 env 自动 skip，不算失败。
- pytest 9.2 的 `-q` 全部通过时不打印 "N passed" 汇总行（只有进度条），数测试用 `pytest --collect-only -q` 每文件行。
