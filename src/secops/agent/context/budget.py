"""上下文工程：在 token 预算内组装"给模型/审批人看的上下文"。

为什么单独一层：
- 不同模型的窗口差异大，业务代码不应该散落"截断到 N 字"的魔数；
- 裁剪必须有优先级：审批关键证据（动作/目标/依据/风险）永远不能被裁掉；
- 被裁掉的内容要留摘要痕迹，排障时能解释"为什么模型没看到这条证据"。

本模块不调用模型：token 用启发式估算（CJK 1 字≈1 token，英文≈4 字符 1 token），
确定性、可测；真实接入时把 estimate_tokens 换成 tokenizer 即可。
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from typing import Any, Iterable

_CJK = re.compile(r"[\u4e00-\u9fff]")

# 这些 kind 是审批/执行的硬证据，预算再紧也必须保留
PINNED_KINDS = frozenset(
    {
        "approval_evidence",  # 动作/目标/理由
        "action",
        "target",
        "risk",
    }
)


def estimate_tokens(text: str) -> int:
    """启发式 token 估算：CJK 每字 1，其余字符每 4 字符 1，向上取整。

    只用于预算控制，不用于计费；计费仍以 provider 返回的 usage 为准。
    """
    if not text:
        return 0
    cjk = len(_CJK.findall(text))
    non_cjk = max(0, len(text) - cjk)
    return int(cjk + math.ceil(non_cjk / 4))


@dataclass(frozen=True)
class ContextItem:
    """一条上下文：kind 决定是否可裁，priority 越大越先保留。"""

    kind: str
    text: str
    priority: int = 0

    @property
    def pinned(self) -> bool:
        return self.kind in PINNED_KINDS

    @property
    def tokens(self) -> int:
        return estimate_tokens(self.text)


@dataclass
class ContextBundle:
    """组装结果：保留项、被裁项、摘要、用量与是否超预算。"""

    items: list[ContextItem] = field(default_factory=list)
    dropped: list[ContextItem] = field(default_factory=list)
    summary: str = ""
    tokens: int = 0
    budget: int = 0
    over_budget: bool = False

    @property
    def text(self) -> str:
        """渲染成一段可直接塞进 prompt 的文本（保留原顺序）。"""
        lines = [item.text for item in self.items]
        if self.summary:
            lines.append(self.summary)
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "tokens": self.tokens,
            "budget": self.budget,
            "over_budget": self.over_budget,
            "kept": [item.kind for item in self.items],
            "dropped": [item.kind for item in self.dropped],
            "summary": self.summary,
        }


def build_context(
    items: Iterable[ContextItem],
    budget: int | None = None,
    summary_chars: int = 180,
) -> ContextBundle:
    """按预算裁剪：pinned 全留 → 其余按 priority 降序尽量留 → 被裁项生成摘要。

    - pinned 项即使超预算也保留（并把 over_budget 标 True）；
    - 非 pinned 项按 priority 从高到低保留；同 priority 保原顺序；
    - 摘要只描述"被裁掉了哪些 kind 与条数"，不伪造内容。
    """
    budget = int(
        budget if budget is not None else os.environ.get("SECOPS_CONTEXT_BUDGET", "800")
    )
    ordered = list(items)
    pinned = [item for item in ordered if item.pinned]
    rest = [item for item in ordered if not item.pinned]

    # 非 pinned 按 priority 降序稳定排序；同优先级保持输入顺序
    rest_sorted = sorted(enumerate(rest), key=lambda pair: (-pair[1].priority, pair[0]))
    kept_rest: list[ContextItem] = []
    dropped: list[ContextItem] = []
    used = sum(item.tokens for item in pinned)
    for _, item in rest_sorted:
        if used + item.tokens <= budget:
            kept_rest.append(item)
            used += item.tokens
        else:
            dropped.append(item)

    # 保持原始相对顺序输出（先 pinned 再 kept_rest 会打乱语义顺序）
    keep_ids = {id(item) for item in pinned} | {id(item) for item in kept_rest}
    final = [item for item in ordered if id(item) in keep_ids]

    summary = ""
    if dropped:
        by_kind: dict[str, int] = {}
        for item in dropped:
            by_kind[item.kind] = by_kind.get(item.kind, 0) + 1
        detail = "、".join(f"{kind}×{count}" for kind, count in sorted(by_kind.items()))
        summary = f"[省略 {len(dropped)} 条超出预算的上下文：{detail}]"[:summary_chars]

    total = sum(item.tokens for item in final)
    return ContextBundle(
        items=final,
        dropped=dropped,
        summary=summary,
        tokens=total,
        budget=budget,
        over_budget=total > budget,
    )


def triage_context(
    alert: dict[str, Any],
    classification: dict[str, Any],
    plan: dict[str, Any] | None = None,
    knowledge: list[dict[str, Any]] | None = None,
    prior_cases: list[dict[str, Any]] | None = None,
    budget: int | None = None,
) -> ContextBundle:
    """分诊场景的上下文组装（审批卡片与审计共用）。

    优先级：审批证据(pinned) > 处置计划 > 运行手册 > 历史先例 > 分类依据摘要。
    `plan` 里的动作/目标/风险作为 pinned 证据；没有动作时用分类结论兜底。
    """
    plan = plan or {}
    items: list[ContextItem] = []

    action = plan.get("action") or {}
    if action:
        items.append(
            ContextItem(
                kind="approval_evidence",
                text=(
                    f"处置动作：{action.get('kind')} → {action.get('target')}；"
                    f"风险：{action.get('risk') or 'high'}"
                ),
                priority=100,
            )
        )
    classification_text = (
        f"分类结论：severity={classification.get('severity')}，"
        f"真阳性={classification.get('is_true_positive')}，"
        f"置信度={classification.get('confidence')}"
    )
    items.append(ContextItem("classification", classification_text, priority=60))

    rationale = classification.get("rationale")
    if rationale:
        items.append(ContextItem("rationale", f"判定依据：{rationale}", priority=40))

    for doc in knowledge or []:
        items.append(
            ContextItem(
                "runbook",
                f"运行手册：{doc.get('title')}（{doc.get('doc_id')}）",
                priority=30,
            )
        )

    for case in prior_cases or []:
        items.append(
            ContextItem(
                "prior_case",
                f"历史先例：{case.get('case_id')} 状态={case.get('status')} "
                f"规则={case.get('rule')} 主机={case.get('host')}",
                priority=20,
            )
        )

    items.append(
        ContextItem(
            "alert",
            f"告警：{alert.get('rule')} @ {alert.get('host')}，"
            f"源 IP {alert.get('src_ip') or '无'}",
            priority=50,
        )
    )
    return build_context(items, budget=budget)
