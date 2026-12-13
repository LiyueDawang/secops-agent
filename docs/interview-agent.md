# Agent 开发岗 · 项目叙事与高频问答

这个项目在 Agent 岗上的定位，不是“安全合规平台”，而是：

> **一个可恢复、可审计、可评测的 Agent 执行层。**
> LangGraph 编排 + 人工审批中断/恢复 + MCP 工具网关 + 幂等副作用台账 + 离线评测。
> 安全运营只是它落地的真实业务场景。

---

## 1. 30 秒版本

“我做一个安全运营的多 Agent 执行系统。模型只负责判断，能不能执行由网关决定：
高危动作在图里 interrupt 等人批，批完从检查点恢复；工具走 MCP，必须带审批令牌；
副作用用幂等台账保证 at-most-once；每次调用写哈希链审计；离线评测覆盖分类、严重度和动作。
现在是 226 个用例（222 通过、4 个外部服务按需跑），实验室 324 条真实告警跑通。
图之外还有上下文工程、意图路由、ReAct 循环、A2A 核心子集 + 真实 HTTP 五端点、MinerU 解析适配、
Milvus/pgvector/memory 三种向量后端、prompt registry 和 SFT 数据管道。
另外做了一个一站式可视化工作台（总览/案件/审批/A2A/知识库/评测/审计/轨迹），
SSE 直播执行、SVG 节点时间线、审批上下文与 A2A 状态机都能现场点开看。”

---

## 2. 架构（画在白板上也够用）

```
告警(SCA/SSH/FIM)
   │
接入归一化 ──► 案件状态机(Postgres) ──► FastAPI 审批/合规台
   │                                      │
   └──► LangGraph 分诊图 ◄────────────────┘
          normalize → enrich → classify → remember(历史案件) → retrieve → decide
                                   │
                        高危 → approval(interrupt)
                                   │ 批准 + HMAC 令牌
                                   ▼
                          MCP 工具 server(block_ip)
                                   │
                     幂等台账 + 哈希链审计 + 运行 trace
```

---

## 3. 三个能讲深的故事

### 3.1 断点恢复不是“重试”

- 图状态由 checkpointer 持久化，`case_id == thread_id`；
- 审批停在 `interrupt()`，进程退出后新进程 `resume` 能接着跑；
- 节点重放安全：`interrupt` 在节点第一行、副作用先占台账、审计写幂等键；
- 实测：进程 A 停在审批退出，进程 B 恢复后处置并结案。

### 3.2 工具权限不是 prompt 里写“不要乱来”

- 工具是独立 MCP server，stdio 协议；
- 高危工具 `block_ip` 必须带 HMAC 令牌，令牌绑定 `case_id / tool / target / exp / jti`；
- 审批通过后由 registry 签发，模型拿不到无审批写权限；
- 动作台账先占位再执行，崩溃/重放不会重复封 IP。

### 3.3 评测不是“看着还行”

- 归一化 → 回放 → 逐条预测 → 对齐人工标注；
- 指标：precision/recall、严重度命中、动作命中、规则归类、覆盖率；
- 改规则/策略必须跑回归；曾用评测抓出“FIM 被误判成隔离主机”的策略错误。

---

## 4. 高频问题与答法

### Q1：为什么用 LangGraph，不自己写状态机？

“我拆了两层：Case 生命周期自己写状态机（跨天、要审计）；Agent 单次推理用 LangGraph。
选它是因为 interrupt/resume、checkpoint、子图、流式事件正好对上审批场景。
代价是双份状态和版本锁定，所以我用 `AgentRuntime` 端口隔离，业务代码不 import langgraph。”

### Q2：状态怎么持久化？进程挂了怎么办？

“checkpointer 存图状态，业务状态存 Postgres。恢复时用 thread_id 取快照，
先看 `next` 是否还停在 approval，再决定 resume。副作用有幂等键，重放不会重复执行。”

### Q3：多 Agent 怎么协作？

“我没有做‘让 agent 自由对话’。现在是 orchestrator-worker：分诊图里节点职责分离，
输出是类型化 state；下一步会把调查/合规做成子图，用显式 handoff 而不是聊天。
理由是可测、可恢复、成本可控。”

### Q4：工具调用失败/超时/参数错怎么处理？

“目前是失败即拒绝、不重试、不降级放行；台账记失败。
生产要补三类：参数错重规划一次、超时退避重试、权限拒绝不重试。
这块我参考过 MCP-Guard 的失败分类，但还没搬过来，是明确的下一步。”

### Q5：怎么防 prompt injection？

“所有工具返回、日志、工单内容都当不可信数据：不拼进 system prompt、
不改变输出 schema；工具白名单和参数校验在网关侧；高危动作必须人批。
这是‘执行层兜底’，不指望模型自觉。”

### Q6：怎么评测 Agent？

“分三层。第一层是分类指标：P/R、严重度、动作、规则映射、覆盖率。
第二层是 Agent 级回归：15 条黄金任务，检查动作、严重度、工具序列、审批，
加上平均步数、p50/p95 和安全违规。
第三层是独立盲测：另写 15 条按策略、不按代码反推的任务，文件哈希冻结。
第一轮 13/15，抓到两个真实缺口：窗口内 8 次 SSH 失败但 Wazuh 给 low 时严重度没升级；
unknown 规则配恶意 IOC 时直接关单。我没有在 v1 上调参，修完后另写 v2，15/15；
又写 v3 覆盖聚合、阈值、未登记资产等，15/15。但 v2/v3 都是修复后写的，
对“修复本身”不盲；下次改策略要写 v4。”

### Q7：成本/延迟怎么控？

“trace 已经实现：每次运行按节点记录耗时、状态、输出摘要，以及 token 和成本；
`/runs` 页面能看时间线，`/api/usage` 能按租户汇总。
价格用环境变量配（美元/百万 token），单次运行有 `SECOPS_TOKEN_BUDGET`，
超了在下个节点边界中止并标 `budget_exceeded`。
现在规则分类器 token 是 0；用假分类器验证过 100 tokens/$0.001、预算 50 会中止。
价格逻辑统一在 `llm/pricing.py`，`llm/calibrate.py` 能调真实 OpenAI 兼容接口、
读 provider 的 usage 算成本。已用 DeepSeek 真实跑过：3 次 × 17 tokens = 51，
按 $0.27/$1.10 每百万算 $0.000016；真实分诊的 classify 节点 255 tokens、$0.000116，
trace 的节点用量和 run 汇总一致。价格是参考 list price，不是账单。”

### Q8：为什么不用 AutoGen/CrewAI？

“对话式多 Agent 难测、难恢复、成本不可控；我的场景要求每一步可审计、可重放。
LangGraph 的显式图更接近工作流引擎，适合有审批和副作用的系统。”

### Q9：这套东西上生产还差什么？

“checkpointer 已经换 Postgres，持久化队列和跨 worker 的 advisory lock 也做了；
SSE 断线重连、OpenTelemetry/Jaeger、compose 一键起、MCP-Guard G1-G5 网关也接了。
还差 worker 崩溃后的 lease 回收、SSO、监控告警、持续评测。
流式输出和取消已经做了，取消是节点边界的协作式取消，不是硬杀线程。
这些我都知道位置，不是‘没想到’。”

### Q10：你个人负责什么？

“从领域建模、图设计、MCP 网关、存储/迁移、API/页面到测试和实验室，全是我做的。
所以我清楚每个取舍的代价，也能现场改。”

### Q11：RAG 怎么做？为什么不用向量库？

“分诊前加了一个 retrieve 节点，从 16 条内部运行手册里取 top 3，写进 plan 和审批摘要。
检索是混合的：BM25 + 512 维 char/word 哈希向量，再用 0.7/0.2/0.1 融合 rerank。
22 条查询上哈希 hybrid Hit@1 1.0。
也接了真实神经向量：nomic-embed-text 768 维（中文 0.864/0.955，偏英文），
bge-m3 1024 维 + pgvector 上向量和 hybrid 都是 1.0，中文“审计链”不再错。
接口留成 `search(query, top_k)`，换模型只改 `agent/rag/` 这一层。
融合不只线性加权：还实现了 RRF（bm25/向量/exact-tag 三路多路召回，Σ1/(60+rank)，
免归一化免调权重），22 条 query 上 RRF 与 RRF+同义词 query 扩展也都是 1.0；
query 扩展是规则版（安全域同义词表，如 ssh↔sshd、brute force↔暴力破解），
语义级改写（LLM/HyDE）是下一步，接口已留点。文档切块模块也写了：
固定窗口/段落/标题/父子块四种策略，重叠与语义边界对齐，父子块按中点挂 parent_id。
文档解析单独一层：MinerU 走 HTTP 适配（PDF/DOCX/OCR→Markdown），不可用时降级
txt/md/pypdf；上传管道有类型/大小白名单、压缩包拒绝、文本截断和临时文件清理。
向量库做了 memory/pgvector/Milvus 三种后端抽象（HNSW/COSINE），env 切换、缺配置明确报错。
RAG 评估用 50 条标注集：Hit@1 1.0、context recall 1.0、context precision 0.363
（top3 噪声比例，我没有把它说成 1.0）。
边界：没有训练过的 cross-encoder；16 条语料太小，RRF 和线性加权打平是预期，
我说的是“两条路都实现、都测、能对比”，不是 RRF 更强。”

### Q13：上下文工程怎么做？

“单独一层：`agent/context`。每条上下文带 kind/priority，按 token 预算裁剪：
pinned（动作/目标/风险/审批证据）永远保留，其余按优先级丢，被裁的生成摘要。
超预算时标 over_budget 而不是偷偷丢证据——审批人要知道系统参考了什么、裁了什么。
token 估算是启发式的（CJK 1 字≈1 token），计费仍以 provider usage 为准。
测试覆盖预算内不裁、超预算按序裁、审批证据不可裁、记忆上限。”

### Q14：Agent 怎么避免死循环？

“两层：ReAct 循环里 max_steps 是硬上限，重复动作检测更早——同一 (action, input)
出现超过 max_repeats 次就终止；终止原因显式返回 final/max_steps/repeated_action/
no_tool/planner_error，编排层据此降级或转人工。工具失败也分类处理：
参数错/权限拒绝不重试，超时/网络最多重试一次，而且重试不绕过幂等台账——
写工具的副作用只会发生一次。”

### Q15：A2A 你实现到什么程度？

“核心子集 + 真实 HTTP，不是完整协议互操作。五个端点：agent card、建 task、
查状态、resume、cancel；`task_id = case_id`，状态从 cases/runs 派生，
复用同一 checkpointer——不另起执行引擎、不建第二张任务表。
高危任务会停在 `input-required`，resume 批准后 completed，拒绝则 failed；
cancel 对审批态任务也能生效（置 cancelled 并写审计）。
现场演示就是 `scripts/a2a-demo.ps1`：建 task → 查状态 → resume → 取消。
明确不做：服务发现、流式 SSE、鉴权（演示级 X-Tenant-Id）、完整错误码、
多 Agent 互操作——ADR-0015 写清了边界和回滚方式。”

### Q12：长期记忆怎么设计？

“分诊图里有一个 remember 节点，召回同租户、终态、rule/host/src_ip 任一匹配的
最近 3 条历史案件，注入审批卡片、plan 和审计链——先例给人看，不参与自动决策。
我刻意做成确定性、只读、可审计：记忆是证据不是规则，任何一次运行不会因为
历史数据改变决策路径，评测可复现。
这也是我对长期记忆三要素的回答：触发（每个案件分诊时）、存储（cases 表就是记忆库，
无需第二套存储）、检索（结构化字段匹配 + 租户隔离）。下一步是语义向量召回
（“相似的攻击手法”而不是相同的字段）、写入策略（哪些案件值得记）和衰减/遗忘。
跨租户数据绝不进上下文，这点测试锁死了。”

---

## 5. 5 分钟演示脚本

1. 打开审批台，登录（展示 RBAC）；
2. 点“直播一条 SSH 暴破” → 展示节点实时推进；
3. 创建一条 SSH 暴破告警 → 图停在审批，展示待审批卡片；
4. 批准 → 展示动作执行、审计校验 OK；
5. 打开运行轨迹 → 展示每个节点耗时、决策依据、命中的运行手册；
6. 打开合规台 → 184 条发现、控制项覆盖、整改任务；
7. 现场改一个参数：把 `SECOPS_CONTEXT_BUDGET` 设成 1，审批卡片仍保留处置证据（上下文工程）；
8. 设 `SECOPS_INVESTIGATION=1` 再跑一条 FIM → 展示调查子图 artifact（A2A handoff）；
9. 说一句：“高危动作不是模型执行的，是审批后带令牌执行的。”

---

## 6. 简历 bullet（可直接改）

- 基于 LangGraph 实现可恢复的 Agent 编排：审批中断/恢复、检查点续跑、节点重放幂等。
- 设计 MCP 工具网关：HMAC 审批令牌绑定案件/工具/目标，高危动作 at-most-once。
- 落地离线评测：分类 P/R、严重度、动作、规则映射与覆盖率，226 个用例（222 通过 + 4 外部服务按需跳过）。
- 建 15 条 Agent 回归 + 三轮盲测：v1 13/15 抓两个缺口，v2/v3 均 15/15。
- 实现 token/成本入 trace 与单次运行预算：超预算在节点边界中止，规则版为 0。
- 实现离线 RAG：BM25 + 512 维哈希向量 + 线性 rerank，命中结果进入处置计划与审批摘要。
- 实现 RRF 多路融合与规则版 query 扩展：三路召回 + 免归一化融合，22 条检索 query Hit@1 1.0。
- 实现历史案件记忆注入：remember 节点召回同租户相似终态案件进审批上下文与审计，记忆只读不干预决策。
- 实现文档切块模块：固定窗口/段落/标题/父子块四种策略，重叠与语义边界对齐。
- 实现上下文工程：token 预算裁剪 + 摘要 + 审批证据不可裁，超预算显式标记。
- 实现意图路由：规则优先 + LLM 可选 + 低置信兜底，路由建议写入案件状态。
- 实现 ReAct 循环与工具失败矩阵：max_steps/重复动作/显式终止原因；重试不绕过幂等台账。
- 实现 A2A 核心子集：AgentCard/Task 生命周期/Message-Artifact/显式 handoff，并暴露真实 HTTP 五端点（input-required/resume/cancel），接入调查子图。
- 实现 MinerU 解析适配 + 上传安全管道 + 50 条 RAG 评估集（context precision/recall）。
- 实现向量库抽象（memory/pgvector/Milvus）与 LLM provider 抽象、prompt registry、SFT 数据管道（不训练）。
- 实现一站式可视化工作台：9 个标签页覆盖案件/审批/A2A/RAG/评测/审计/轨迹，SSE 直播 + SVG 执行图/状态机，纯静态无构建。
- 实现 LLM 计费校准 CLI：真实 DeepSeek 3 次 51 tokens/$0.000016，分诊 classify 255 tokens/$0.000116。
- 实现 SSE 流式节点事件与协作式取消：取消在节点边界生效，审计留痕，不硬杀线程。
- 实现 Postgres checkpointer + 持久化队列 + 跨 worker 案件锁（pg advisory lock）。
- 实现 SSE 事件持久化/Last-Event-ID 重连、OTel/Jaeger 节点 span、compose 一键部署。
- 接入 Wazuh 真实告警 324 条，产出 139 个案件与 184 条合规发现，审计链可验真。

---

## 7. 不要说的话

- “我们生产环境……”——没有生产，别编。
- “多 Agent 自主协作”——现在不是，别把节点说成自治 agent。
- “准确率 100%”——种子标注推出来的 1.0，主动说明偏乐观。


