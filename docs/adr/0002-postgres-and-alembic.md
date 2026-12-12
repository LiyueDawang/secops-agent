# ADR-0002：业务库双跑 SQLite/Postgres，checkpointer 暂留 SQLite

- 日期：2026-12-07
- 状态：已接受（P2.2）
- 决策人：项目负责人

## 背景

P1/P2.1 的业务库是手写 `sqlite3`。它适合单机开发，但审批台一旦多 worker、
或者要多机部署，SQLite 的文件锁和本地文件就成了硬约束。企业交付通常要求 Postgres。

同时，LangGraph 的 checkpoint 是另一套状态：它记录图执行到哪一步，
和业务表（cases/action_ledger/audit_events）不是一回事。

## 决策

1. 业务库重写为 **SQLAlchemy Core**，一套代码同时支持 SQLite 与 Postgres；
2. DDL 交给 **Alembic**（`0001_initial`），本地/测试可用 `create_schema=True` 省事；
3. Postgres 用 `postgresql+psycopg2://`，本地脚本 `scripts/start-postgres.ps1`；
4. **checkpointer 暂时保留 SQLite**，P2.2 只迁业务库。

## 理由

- 业务表结构简单（三张表），SQLAlchemy Core 足够，不需要 ORM；
- 方言差异集中在 upsert：SQLite/Postgres 各取 `on_conflict_do_update`；
- 审计链、幂等台账的语义与库无关，可以在两种库上跑同一套测试；
- checkpoint 换 Postgres 需要 `langgraph-checkpoint-postgres` + 迁移历史线程，
  风险和业务表迁移不同，拆开做更稳。

## 代价

- 两套方言都要测（设 `SECOPS_TEST_POSTGRES` 跑集成测试）；
- checkpointer 仍是本地文件：多 worker / 多机部署前必须换掉，否则断点恢复会找不到线程；
- 还没有 SQLite → Postgres 的历史数据搬运脚本；lab 数据可以 replay 重建；
- 进程内锁只能保护单进程，多 worker 需要数据库级锁/队列。

## 备选

| 方案 | 否决理由 |
|---|---|
| 继续用 SQLite | 多 worker / 多机不可行 |
| 上 ORM（SQLModel 等） | 三张表用不上，反而增加抽象 |
| 业务库和 checkpointer 一起迁 | 一次改两层，出问题难定位；分开做 |
| 直接换 Temporal | 对 P2 过重，Case 层未来再评估 |
