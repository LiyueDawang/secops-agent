"""离线评测：把 labels.jsonl 和 replay 的 predictions.jsonl 对齐算指标。

没有评测的“持续测试”只是持续看日志。这里定义四个真正会被追问的指标：
    TP/FP/FN/TN、severity 命中、action 命中、rule 命中，以及覆盖率。
"""

from __future__ import annotations

from typing import Any, Iterable

_LEVELS = ["low", "medium", "high", "critical"]


def _ratio(numerator: int, denominator: int) -> float | None:
    if denominator == 0:
        return None
    return round(numerator / denominator, 3)


def _level_index(value: Any) -> int | None:
    try:
        return _LEVELS.index(str(value).lower())
    except ValueError:
        return None


def evaluate(
    labels: Iterable[dict[str, Any]],
    predictions: Iterable[dict[str, Any]],
) -> dict[str, Any]:
    pred_by_id: dict[str, dict[str, Any]] = {}
    for prediction in predictions:
        key = prediction.get("wazuh_alert_id")
        if key is not None:
            pred_by_id[str(key)] = prediction

    labeled = [item for item in labels if item.get("wazuh_alert_id") is not None]
    matched = [item for item in labeled if str(item["wazuh_alert_id"]) in pred_by_id]
    missing = [
        str(item["wazuh_alert_id"])
        for item in labeled
        if str(item["wazuh_alert_id"]) not in pred_by_id
    ]

    tp = fp = fn = tn = 0
    severity_exact = severity_adjacent = severity_n = 0
    action_ok = action_n = 0
    rule_ok = rule_n = 0

    for label in matched:
        prediction = pred_by_id[str(label["wazuh_alert_id"])]

        actual = bool(label.get("is_true_positive"))
        predicted = prediction.get("is_true_positive") is True
        if actual and predicted:
            tp += 1
        elif actual:
            fn += 1
        elif predicted:
            fp += 1
        else:
            tn += 1

        label_level = _level_index(label.get("severity"))
        pred_level = _level_index(prediction.get("severity"))
        if label_level is not None and pred_level is not None:
            severity_n += 1
            severity_exact += int(label_level == pred_level)
            severity_adjacent += int(abs(label_level - pred_level) <= 1)

        if label.get("expected_action"):
            action_n += 1
            action_ok += int(prediction.get("action") == label["expected_action"])

        if label.get("attack"):
            rule_n += 1
            rule_ok += int(prediction.get("rule") == label["attack"])

    return {
        "labeled": len(labeled),
        "matched": len(matched),
        "coverage": _ratio(len(matched), len(labeled)),
        "missing_predictions": missing[:20],
        "confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
        "precision": _ratio(tp, tp + fp),
        "recall": _ratio(tp, tp + fn),
        "f1": _ratio(2 * tp, 2 * tp + fp + fn),
        "severity_exact": _ratio(severity_exact, severity_n),
        "severity_within_one": _ratio(severity_adjacent, severity_n),
        "action_accuracy": _ratio(action_ok, action_n),
        "rule_accuracy": _ratio(rule_ok, rule_n),
    }
