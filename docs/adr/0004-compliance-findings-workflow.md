# ADR-0004：合规发现（findings）是一等对象，不是告警

- 日期：2026-12-07
- 状态：已接受（P3）
- 决策人：项目负责人

## 背景

实验室真实数据里，185/324 条告警是 Wazuh SCA（CIS 基线扫描）结果。
它们之前被归到 `compliance_finding`，然后当案件自动关单：

- 分析师的案件列表被合规噪音淹没；
- 合规证据（policy、check、framework 映射、remediation）被丢掉；
- “安全运营 + 合规”这个产品定位没有落点。

## 决策

1. SCA 告警**不进案件队列**，归一化时提取 `policy / check_id / title / result / compliance / remediation`；
2. 新增 `findings` 表，按 `tenant + host + policy + check_id` 去重，保留 `first_seen / last_seen`；
3. 状态：`open / acknowledged / risk_accepted / fixed`；重扫时失败会重开 fixed，`risk_accepted` 保持；
4. 提供摘要与**证据指纹**：对所有 finding 的 `(key, result, status, last_seen)` 排序后做 SHA-256；
5. 状态变更写审计链（`case_id = compliance:{finding_key}`），和案件审计用同一条链；
6. API/页面：`/compliance`、`/api/compliance/findings|summary`、`POST .../status`。

## 理由

- 告警和合规发现的生命周期不同：告警要处置，发现要整改/验收；
- 两套对象共用同一套资产、审计和证据模型，才是“一体化”而不是拼盘；
- 证据指纹让“这份报告对应哪次扫描结果”可复核；
- 不建案件可以避免 185 条噪音把审批台淹没，同时保留合规数据。

## 代价

- 两条摄取路径：replay 里要对 `compliance_finding` 分流；
- findings 没有案件 SLA/审批流，整改跟踪要靠状态机（目前只有状态，没有负责人/截止日期）；
- 框架映射直接用 Wazuh SCA 的 `compliance` 字段（CIS/NIST/PCI 等），
  还没有做等保 2.0 的显式控制项目录与映射；
- 去重键不含 `scan_id`：同一检查跨多次扫描只保留一条，历史趋势目前看不了（需要再加 scan 表）。

## 备选

| 方案 | 否决理由 |
|---|---|
| 继续把 SCA 当案件 | 噪音淹没 SOC，合规信息丢失 |
| 单独做一个合规平台 | 资产/审计/证据要重复造，违背一体化定位 |
| 只存原始 JSON 不建表 | 无法做状态、摘要、去重与证据指纹 |
