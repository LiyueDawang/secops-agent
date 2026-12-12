# ADR-0003：工具走 MCP，审批令牌做本地网关

- 日期：2026-12-07
- 状态：已接受（P2.3）
- 决策人：项目负责人

## 背景

P1 的工具（资产、情报、封 IP）是进程内函数：

- 没有进程/协议边界，Agent 和副作用在同一个 Python 进程里；
- 无法替换成真实系统（Wazuh active response、CMDB、TIP）；
- 审批约束只靠图里的 if，任何拿到 `tools` 对象的代码都能直接调 `execute_action`。

企业形态里，工具调用应该过一次网关：能调什么、以谁的身份、执行后留什么证据。

## 决策

1. 工具以 **MCP server** 暴露（stdio）：`asset_lookup` / `ioc_reputation` / `block_ip`；
2. 业务侧用 **`MCPToolClient`** 常驻 stdio session，后台线程跑 asyncio，对外同步 `call_tool`；
3. 高危工具 `block_ip` 必须带 **HMAC 审批令牌**，绑定 `case_id / tool / target / exp / jti`；
4. 审批通过后由 `MCPToolRegistry` 签发令牌，再调 MCP；
5. 动作台账仍在业务侧，先占位再调用，保证 at-most-once；
6. 生产替换点：`mcp_gateway` 的本地令牌校验换成 **MCP-Guard** 的审批令牌与审计，
   客户端接口不变。

## 理由

- 进程边界让“Agent 直接碰副作用”变难，工具可以独立部署/替换；
- 令牌把审批从“图里的约定”变成“工具侧的强制校验”；
- MCP 是标准协议，后续接 MCP-Guard、接真实工具（Wazuh API）都不用改编排层；
- 本地令牌是最小实现，避免 P2 阶段就被 MCP-Guard 的部署依赖绑死。

## 代价

- 多一个常驻子进程；客户端要处理 async/sync 边界（后台事件循环）；
- 令牌密钥 `SECOPS_TOOL_SECRET` 要管好，默认值只能用于开发；
- MCP server 目前是无状态的（幂等靠客户端台账），多实例部署要把台账/令牌状态外置；
- SDK 2.x API 与 1.x 差异大（`FastMCP` → `MCPServer`），升级要锁版本；
- 工具失败目前直接返回失败、不重试；生产要补重试/降级策略与告警。

## 备选

| 方案 | 否决理由 |
|---|---|
| 继续进程内函数 | 没有边界，审批校验可被绕过 |
| 直接接 MCP-Guard | 依赖其 Postgres/Ollama 部署，P2 阶段太重 |
| MCP over HTTP | 多一层服务与鉴权，本地开发收益低 |
| 自己写 JSON-RPC | 重复造协议，兼容性风险高 |
