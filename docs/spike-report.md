# P1 Spike 报告：分诊垂直切片

- 日期：2026-12-06
- 范围：一条告警的归一化 → 富化 → 分类 → 决策 → 人工审批 → 处置 → 审计
- 结论：**技术路径可行**。9/9 测试通过，两进程演示跑通；进入 P2 前需要补真实数据源与 MCP 工具层。

> 注：本文记录的是 P1 当时的 9 个用例。后续加入 Wazuh 接入层（13 个）、离线评测（3 个）、
> 动作策略（+1）、审批台（7 个）、Postgres（9 个）、MCP（6 个）、合规（4 个）、认证（9 个）、
> 轨迹（3 个）、Agent 评测（2 个）、流式取消（3 个）、盲测（3 个）、策略修复（3 个）、
> 用量（3 个）、知识库（5 个）、计费校准（3 个）、检索评测（2 个）、embedding（4 个）、
> 队列（3 个）、SSE（2 个）、OTel（2 个）与 MCP-Guard（4 个）后，总数变为 109，
> 见 `README.md`。

## 1. 环境

| 项 | 值 |
|---|---|
| OS | Windows 11（10.0.26200） |
| Python | 3.12.14（`.venv`） |
| langgraph | 1.2.25 |
| langgraph-checkpoint | 4.3.2 |
| langgraph-checkpoint-sqlite | 3.1.3 |
| pydantic / pytest | 2.14.4 / 9.2.0 |
| 存储 | SQLite（业务库 `store.db` 与检查点库 `checkpoints.db` 分文件） |
| 外部依赖 | 测试与演示均不联网；LLM 分类器未启用 |

## 2. 测试结果

```
9 passed
```

| # | 用例 | 结果 |
|---|---|---|
| 1 | 低危自动关单 | ✅ |
| 2 | 高危中断 → 批准 → 处置 → 结案 | ✅ |
| 3 | 拒绝不执行 | ✅ |
| 4 | 超时不执行 | ✅ |
| 5 | 重复 resume 不重放 | ✅ |
| 6 | 动作台账幂等 | ✅ |
| 7 | 关连接（模拟进程被杀）后恢复 | ✅ |
| 8 | 审计内容篡改可检出 | ✅ |
| 9 | 审计中间删行可检出 | ✅ |

## 3. 端到端证据（两进程）

第一轮：`--case scan` 与 `--case ssh` 在同一个进程里启动；
`--case ssh` 停在 `approval` 后**进程退出**。
第二轮：全新进程 `--case ssh --approve` 从检查点恢复。

| 时间（UTC） | 事件 | 说明 |
|---|---|---|
| 15:29:43 | `INC-SCAN-001 / case_closed` | 低危自动结案，审计 seq=1 |
| 15:29:43 | `INC-SSH-001` 进入 `approval` | 进程退出，检查点落盘 |
| 15:29:47 | 新进程恢复，读回 `classification` / `plan` | 证明状态不是内存残留 |
| 15:29:47 | `INC-SSH-001 / action_executed` | 审批通过，`isolate_host` 执行一次，seq=2 |
| 15:29:47 | `INC-SSH-001 / case_closed` | 状态 `contained`，seq=3 |

审计校验输出：

```
审计链校验：OK
[1] INC-SCAN-001 case_closed      3b86d9c1bab3
[2] INC-SSH-001  action_executed  36a2420684cb
[3] INC-SSH-001  case_closed      df73590c382b
```

## 4. 验证到的关键语义

1. **跨进程恢复**：LangGraph 的 SQLite checkpointer 在 `close()` 后仍可被新进程读回，
   `next=["approval"]`、中间结果（classification/plan）都在。
2. **中断前后无副作用**：`interrupt()` 位于 `approval` 节点第一行，
   恢复时节点重放不会重复调用工具。
3. **动作幂等**：`action_ledger` 主键为 `case_id:action_id`，
   第二次执行返回 `duplicate=true`，台账计数保持 1。
4. **审计幂等**：`action_executed` 与 `case_closed` 都带 `idem_key`，
   节点重放不会写重复事件。
5. **终态保护**：对已完结线程再次 `resume`，运行时直接返回 `completed`，不重放图。

## 5. 踩坑与修正

### 5.1 pip 解析 langgraph 卡死

现象：`pip install langgraph` 跑了 9 分钟、CPU 111s、site-packages 仍为空。
原因：pip 在 langgraph / langchain-core 的大量历史版本间回溯。

做法：改用 `uv`，`Resolved 46 packages in 3.99s`、`Installed in 1.62s`。
本机 uv 默认缓存目录 `%LOCALAPPDATA%\uv\cache` 不可写，改用项目内 `UV_CACHE_DIR`。

### 5.2 审计删行测试假通过

现象：`test_audit_deletion_detected` 第一次失败——删除后 `verify()` 返回 `True`。

原因：当时只产生了**一条**审计事件，删掉它之后链为空，空链遍历直接返回成功。

修正：测试改成先制造两条事件再删第一条，断链可检出。
同时确认这是真实边界：**空链 / 尾部截断都无法只靠链自证**，
生产必须加锚点与期望条数校验（P2 补）。

### 5.3 版本相关 API 以实测为准

LangGraph 1.2.25 的实际行为（`SqliteSaver(conn)`、`Command(resume=...)`、
`snapshot.tasks[].interrupts`）与旧文档示例有差异。
做法：安装后先用最小脚本验证 API，再写业务，避免按记忆写代码。

## 6. 结论

- **可行**：LangGraph 负责 agent 层、自研状态机负责 Case 层，边界清晰，互不污染；
- **代价可控**：多一层 `AgentRuntime` 适配，换来业务可测、审计独立、框架可替换；
- **真正的风险不在框架**，而在数据：没有真实告警，分诊质量无从评估。

## 7. 进入 P2 的前置条件

1. Wazuh manager + 2 台被控机跑起来，攒两周真实告警；
2. 50 条人工标注（真阳性/误报 + 期望严重度），作为回归基线；
3. 把资产/情报/隔离三个工具包成 MCP server，接 MCP-Guard；
4. 审批超时改成定时扫描（现在靠手动 resume 模拟）。
