# ADR-0012 A2A 核心子集（D7=B）与显式 handoff

## 背景
A2A 是 Agent 岗高频协议题（12 次），但完整协议（流式/鉴权/服务发现/跨组织）
与"可控执行层"关联弱。评估后选 D7=B：handoff（P0）+ 核心子集（P1）。

## 决策
实现四件，边界钉死：
1. AgentCard：技能 + 输入/输出 schema + 版本（静态 JSON）；
2. Task 生命周期：`submitted → working → completed/failed`，终态不可逆、重复操作幂等；
3. Message / Artifact：结构化 part（text/data），构造时校验；
4. 显式 handoff 契约：`HandoffContract.delegate` 幂等、handler 异常落 failed、
   `should_handoff` 只对 investigate 决策生效。
真实接入：`decide=investigate` 且 `SECOPS_INVESTIGATION=1` 时调调查子图，
artifact 写入 `plan.investigation`。

## 明确不做
服务发现、流式传输、鉴权、多 Agent 互操作、真实网络协议、完整错误码。
理由：与本地演示/评测无关，收益低于成本；需要时在 `agent/a2a` 之上扩展。

## 验证
`tests/test_a2a.py`（Card/状态机/幂等/handoff 失败）、`tests/test_investigation.py`。
