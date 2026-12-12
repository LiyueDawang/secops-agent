"""历史案件记忆：把相似已处理案件注入分诊上下文。

设计取舍：
- 只读、只注入，不替人做决定：历史先例出现在审批卡片与审计链里，
  由审批人参考，决策逻辑（classify/decide）不变；
- 召回是"确定性相似"而不是向量相似：同规则 +1、同主机 +1、同源 IP +1，
  至少命中一项才进候选，按更新时间取最近 top_k；
- 只取终态案件（closed/contained/rejected/timeout/cancelled），
  进行中的案件不是"先例"；
- 按租户隔离：只召回同租户案件，跨租户数据不进上下文。

边界：这是案件级浅层记忆（结构化字段匹配）。要做"长期记忆"得再补
语义向量召回 + 写入策略（哪些案件值得记）+ 衰减/遗忘；接口上
`recall(alert, tenant_id) -> list[dict]` 留成可替换的点。
"""

from __future__ import annotations

from typing import Any

# 只把终态案件当先例。
TERMINAL_STATUSES = ("closed", "contained", "rejected", "timeout", "cancelled")


class CaseMemory:
    def __init__(self, store, top_k: int = 3, scan_limit: int = 500) -> None:
        self._store = store
        self.top_k = max(1, top_k)
        self.scan_limit = max(top_k, scan_limit)

    def recall(
        self,
        alert: dict[str, Any],
        tenant_id: str,
        exclude_case_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """召回与当前告警相似的历史案件（终态、同租户）。"""
        rule = str(alert.get("rule") or "").strip()
        host = str(alert.get("host") or "").strip()
        src_ip = str(alert.get("src_ip") or "").strip()

        rows = self._store.similar_cases(
            tenant_id=tenant_id,
            rule=rule or None,
            host=host or None,
            src_ip=src_ip or None,
            exclude_case_id=exclude_case_id,
            limit=self.scan_limit,
        )

        matches = []
        for row in rows:
            row_rule = str(row.get("rule") or "")
            row_host = str(row.get("host") or "")
            row_src = str(row.get("src_ip") or "")
            reasons = []
            if rule and row_rule == rule:
                reasons.append("rule")
            if host and row_host == host:
                reasons.append("host")
            if src_ip and row_src == src_ip:
                reasons.append("src_ip")
            if not reasons:
                continue
            matches.append(
                {
                    "case_id": row["case_id"],
                    "rule": row_rule,
                    "host": row_host,
                    "src_ip": row_src,
                    "status": row.get("status"),
                    "severity": row.get("severity"),
                    "updated_at": row.get("updated_at"),
                    "matched_on": reasons,
                }
            )
            if len(matches) >= self.top_k:
                break
        return matches

    @staticmethod
    def summary(prior_cases: list[dict[str, Any]]) -> str:
        """给审批人看的单行摘要。"""
        if not prior_cases:
            return ""
        parts = []
        for case in prior_cases:
            parts.append(
                f"{case['case_id']}({case['status']})"
                f"{'/' + case['severity'] if case.get('severity') else ''}"
            )
        return "历史先例: " + "、".join(parts)
