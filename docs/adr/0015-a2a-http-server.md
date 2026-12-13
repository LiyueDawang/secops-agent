# ADR-0015 A2A 核心子集 + 真实 HTTP 服务（v2.2，D7=C）

## 背景
v2.1 的 D7=B 只做了进程内 handoff 契约，够讲"多 Agent 委托"，但面试官追问
"A2A 怎么落地/能不能现场演示"时，没有 HTTP 形态。v2.2 决定补真实 HTTP 服务，
但仍不做完整协议互操作。

## 决策
在 `agent/a2a` 增加 `executor.py / server.py / client.py`，固定五个端点：

| 端点 | 作用 |
|---|---|
| `GET /.well-known/agent-card.json`（`agent.json` 为别名） | Agent Card：技能 + 输入/输出 schema + 版本 |
| `POST /tasks` | 创建 task（`task_id = case_id`，可幂等重入） |
| `GET /tasks/{task_id}` | 查询状态与 artifact；`input-required` 时带审批 payload |
| `POST /tasks/{task_id}/resume` | 审批结论回传，恢复 task |
| `POST /tasks/{task_id}/cancel` | 取消：运行中协作式；审批态置 cancelled |

**硬约束**：
- `task_id = case_id`，状态从 `cases.status` + runtime 快照**派生**，不建第二张任务表；
- 执行复用 `TriageService.open_case / decide / cancel_task` 与同一 checkpointer，
  **不另起执行引擎**；
- task 状态机：`submitted → working ⇄ input-required → completed/failed/cancelled`，
  终态不可逆、重复操作幂等；
- 本层不 import `domain/*`：executor 通过注入的 service/store 工作，路由由
  `platform/api` 装配（`app.include_router`）。

## 这不是 A2A 线协议
A2A spec 是 JSON-RPC 2.0 + SSE 流式。本项目实现的是 **REST 语义映射**，
面试口径必须说"实现了 A2A 核心子集的服务端形态"，不能说"实现了 A2A 协议"。

## 明确不做
服务发现、流式（SSE）、鉴权、完整错误码、多 Agent 互操作、跨组织身份。
演示级鉴权：`X-Tenant-Id` 头（默认 t1），无 token；生产必须加 token / 双向 TLS，
且 `task_id` 不能由客户端随意指定（防越权）。

## 取舍
- 同 app 根路径挂载：复用 store/checkpointer，测试与 demo 简单；代价是与业务 API
  同进程，生产应拆服务；
- task 不落独立表：`task_id = case_id` 让状态单点（cases/runs），代价是"一个案件
  只能对应一个 task"（符合当前场景）；
- 取消审批态任务会置 `cancelled` 并写审计；此时 checkpointer 仍停在 interrupt，
  后续 decide 会被状态检查拒绝（不会把已取消案件又执行掉）。

## 验证
- `tests/test_a2a_http.py`（13 个）：card、创建/查询、input-required、resume 批准/拒绝、
  cancel、幂等、404/400/409、租户隔离、client-server loopback；
- `tests/test_a2a.py` 增加 input-required/cancel 状态迁移测试；
- 演示：`scripts/a2a-demo.ps1`（起 API → card → 建 task → 查状态 → resume →
  低危 task → cancel）。

## 回滚
删除 `agent/a2a/{executor,server,client}.py` 与 `platform/api/app.py` 中的
`include_router` 三行即可；`models/handoff/card` 与现有测试不受影响。
