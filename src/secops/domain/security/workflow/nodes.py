"""分诊图的节点。

节点都是纯函数风格：只读写 state，副作用集中在 execute（且幂等）。
这样做的好处是图可以被回放、可以被测试，也可以换运行时。
"""

from __future__ import annotations

from typing import Any, Callable

from langgraph.types import interrupt

from secops.agent.context import triage_context
from secops.platform.audit import AuditChain
from secops.platform.models import CaseStatus
from secops.domain.security.tools import ToolRegistry
from secops.domain.security.workflow.classifier import Classifier
from secops.domain.security.workflow.state import TriageState

NodeFn = Callable[[TriageState], dict[str, Any]]

# 规则类型 → 默认动作。
# 原则：影响面能确定的才自动处置（封 IP），不确定的先取证（FIM/Web），扫描类直接关。
_RULE_ACTIONS = {
    "ssh_bruteforce": "block_ip",
    "failed_logon": "block_ip",
    "suspicious_login": "investigate",
    "fim_tamper": "investigate",
    "web_scan": "investigate",
    "port_scan_internal": "close",
    "ssh_auth_failure": "close",
    "login_success": "close",
    "compliance_finding": "close",
}


def build_nodes(
    store,
    auditor: AuditChain,
    tools: ToolRegistry,
    classifier: Classifier,
    knowledge=None,
    memory=None,
    investigator=None,
) -> dict[str, NodeFn]:
    def normalize(state: TriageState) -> dict[str, Any]:
        """告警归一化：校验必填字段、补默认值；缺 rule/host 直接抛错（不猜）。"""
        alert = dict(state.get("alert") or {})
        # src_ip 不是必填：FIM、合规类告警本来就没有源 IP
        missing = [key for key in ("rule", "host") if not alert.get(key)]
        if missing:
            raise ValueError(f"告警缺少必填字段: {missing}")
        alert["rule"] = str(alert["rule"])
        alert["host"] = str(alert["host"])
        alert["src_ip"] = str(alert["src_ip"]) if alert.get("src_ip") else None
        alert.setdefault("severity_hint", "unknown")
        alert.setdefault("ts", "")
        return {"alert": alert}

    def enrich(state: TriageState) -> dict[str, Any]:
        """富化：查资产与 IOC 情报；失败由工具层保证返回 unknown 而不是抛错。"""
        alert = state["alert"]
        return {
            "asset": tools.asset_lookup(alert.get("host")),
            "intel": tools.ioc_reputation(alert.get("src_ip")),
            "tools": ["asset_lookup", "ioc_reputation"],
        }

    def classify(state: TriageState) -> dict[str, Any]:
        """分类：规则版（默认）或 OpenAI 兼容模型；输出 severity/TP/依据/用量。"""
        result = classifier.classify(
            state["alert"], state.get("asset", {}), state.get("intel", {})
        )
        return {"classification": result}

    def remember(state: TriageState) -> dict[str, Any]:
        """历史案件注入：召回相似终态案件，只作证据，不改决策。

        memory 为 None（如单测直接 build_nodes 不接记忆）时返回空列表，
        保证 state["case_memory"] 键恒存在，下游 decide/approval/finalize
        可以直接 get 而不必判空。
        """
        if memory is None:
            return {"case_memory": []}
        prior = memory.recall(
            state["alert"],
            state.get("tenant_id", ""),
            exclude_case_id=state.get("case_id"),
        )
        return {"case_memory": prior}

    def retrieve(state: TriageState) -> dict[str, Any]:
        """检索运行手册：用 rule/description/severity 拼 query，取 top3 进 state。"""
        if knowledge is None:
            return {"knowledge": []}
        alert = state["alert"]
        query = " ".join(
            str(alert.get(key) or "")
            for key in ("rule", "description", "severity_hint")
        )
        return {"knowledge": knowledge.search(query, top_k=3)}

    def decide(state: TriageState) -> dict[str, Any]:
        """决策：规则类型定动作；高危且真阳性才走审批，其余关单/转调查。

        动作原则见 _RULE_ACTIONS：能确定影响面的才自动处置（封 IP），
        FIM/Web 先取证；没有处置目标时降级转人工，不硬执行。
        """
        classification = state["classification"]
        alert = state["alert"]
        rule = str(alert.get("rule", "unknown"))
        action_kind = _RULE_ACTIONS.get(rule, "investigate")

        if not classification.get("is_true_positive") or action_kind == "close":
            plan = {
                "decision": "auto_close",
                "reason": "误报/低风险，或该规则不需要自动处置",
            }
        elif action_kind == "investigate":
            plan = {
                "decision": "investigate",
                "reason": "需要人工调查或取证，不自动处置",
            }
        else:
            target = alert.get("src_ip") if action_kind == "block_ip" else alert.get("host")
            if not target:
                plan = {
                    "decision": "investigate",
                    "reason": f"{action_kind} 缺少处置目标，转人工",
                }
            else:
                plan = {
                    "decision": "request_approval",
                    "action": {
                        "action_id": f"{action_kind}-1",
                        "kind": action_kind,
                        "target": target,
                        "risk": "high",
                    },
                }
        docs = state.get("knowledge") or []
        if docs:
            plan["runbook"] = {
                "doc_id": docs[0].get("doc_id"),
                "title": docs[0].get("title"),
            }
        prior = state.get("case_memory") or []
        if prior:
            # 历史先例只作证据：写进 plan 供审批卡片/审计链引用，
            # 不参与上面的决策分支（记忆不改变自动决策路径，保证可复现）
            plan["prior_cases"] = {
                "count": len(prior),
                "top": [
                    {
                        "case_id": case.get("case_id"),
                        "rule": case.get("rule"),
                        "host": case.get("host"),
                        "src_ip": case.get("src_ip"),
                        "status": case.get("status"),
                        "severity": case.get("severity"),
                    }
                    for case in prior[:3]
                ],
            }
        # 显式 handoff：只有 investigate 决策才把案件交给调查子图；
        # 子图失败不影响主流程（降级为人工调查），这是"子 Agent 挂了"的兜底
        if plan["decision"] == "investigate" and investigator is not None:
            plan["handoff"] = {
                "skill": "investigate.case",
                "condition": "decision=investigate",
            }
            try:
                plan["investigation"] = investigator(
                    alert=alert,
                    asset=state.get("asset") or {},
                    intel=state.get("intel") or {},
                )
            except Exception as exc:  # noqa: BLE001 - handoff 失败要降级而不是炸主链
                plan["investigation"] = {"status": "failed", "error": str(exc)}
        # 上下文工程：按预算裁剪并记录用量；审批证据 pinned，预算再紧也不会被裁
        bundle = triage_context(
            alert,
            classification,
            plan,
            knowledge=state.get("knowledge"),
            prior_cases=prior,
        )
        plan["context"] = bundle.to_dict()
        return {"plan": plan}

    def approval(state: TriageState) -> dict[str, Any]:
        """高危动作的人工闸门。

        interrupt 必须放在节点最前面、且之前不能有任何副作用：
        恢复时这个节点会从头重放一遍。
        """
        plan = state["plan"]
        alert = state["alert"]
        classification = state["classification"]

        answer = interrupt(
            {
                "type": "approval_request",
                "case_id": state["case_id"],
                "severity": classification.get("severity"),
                "summary": (
                    f"{alert['rule']} @ {alert['host']} "
                    f"(源 IP {alert['src_ip']})"
                ),
                "rationale": classification.get("rationale", ""),
                "action": plan["action"],
                "runbook": plan.get("runbook"),
                # 历史先例（无先例时为空列表，键恒存在，审批台可稳定渲染）
                "prior_cases": plan.get("prior_cases", {}).get("top", []),
                # 上下文工程结果：审批人能看到"模型/系统实际参考了什么、裁掉了什么"
                "context": plan.get("context"),
                "options": ["approve", "reject"],
                "expires_in_seconds": 900,
            }
        )
        if not isinstance(answer, dict):
            answer = {"approved": None, "reason": "invalid_resume_payload"}
        return {"approval": answer}

    def execute(state: TriageState) -> dict[str, Any]:
        """执行处置：只有审批通过才调工具；幂等键 = case_id:action_id。

        审计带同一幂等键：节点重放（resume 会重放 approval 之后的节点）
        不会写第二条 action_executed。
        """
        approval = state.get("approval") or {}
        action = state["plan"]["action"]

        if approval.get("approved") is not True:
            return {"action_result": {"executed": False, "reason": "not_approved"}}

        idem_key = f"{state['case_id']}:{action['action_id']}"
        result = tools.execute_action(
            state["case_id"], action, idem_key, approval=approval
        )
        # 审计带幂等键：节点重放不会写第二条
        auditor.append(
            state["case_id"],
            "action_executed",
            {
                "action": action,
                "result": result,
                "approver": approval.get("approver", ""),
            },
            idem_key=f"audit:action:{idem_key}",
        )
        return {"action_result": result, "tools": [action["kind"]]}

    def finalize(state: TriageState) -> dict[str, Any]:
        """结案：按 decision/approval 映射终态、写案件状态与 case_closed 审计。

        终态语义：自动关单/调查后关闭=closed；批准执行=contained；
        拒绝=rejected；无有效审批结论=timeout。
        """
        plan = state["plan"]
        approval = state.get("approval") or {}
        classification = state.get("classification", {})
        decision = plan["decision"]

        if decision == "auto_close":
            status = CaseStatus.CLOSED.value
            outcome, reason = "auto_closed", plan.get("reason", "")
        elif decision == "investigate":
            status = CaseStatus.CLOSED.value
            outcome, reason = "investigated", plan.get("reason", "")
        elif approval.get("approved") is True:
            status = CaseStatus.CONTAINED.value
            outcome, reason = "contained", "审批通过，处置已执行"
        elif approval.get("approved") is False:
            status = CaseStatus.REJECTED.value
            outcome = "rejected"
            reason = approval.get("note") or approval.get("reason") or "审批拒绝"
        else:
            status = CaseStatus.TIMEOUT.value
            outcome = "approval_timeout"
            reason = approval.get("reason") or "审批超时或未返回有效结论"

        store.set_status(state["case_id"], status, severity=classification.get("severity"))
        auditor.append(
            state["case_id"],
            "case_closed",
            {
                "decision": decision,
                "outcome": outcome,
                "reason": reason,
                "severity": classification.get("severity"),
                "action_result": state.get("action_result"),
                "runbook": plan.get("runbook"),
                # 先例进审计：结案时可回查"当时参考了哪些历史案件"
                "prior_cases": plan.get("prior_cases", {}).get("top", []),
            },
            idem_key=f"finalize:{state['case_id']}",
        )
        return {"status": status}

    return {
        "normalize": normalize,
        "enrich": enrich,
        "classify": classify,
        "remember": remember,
        "retrieve": retrieve,
        "decide": decide,
        "approval": approval,
        "execute": execute,
        "finalize": finalize,
    }
