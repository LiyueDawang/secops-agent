"""模型价格与成本估算。

价格单位：美元 / 百万 token。
优先读 `SECOPS_LLM_PRICES`（JSON：{"model": {"input": 0.27, "output": 1.10}}），
否则回退到 `SECOPS_LLM_INPUT_PRICE_PER_M` / `SECOPS_LLM_OUTPUT_PRICE_PER_M`。
"""

from __future__ import annotations

import json
import os
from typing import Any


def _env_float(name: str) -> float | None:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return None
    try:
        return float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} 必须是数字，当前值无法解析") from exc


def load_price_table() -> dict[str, Any]:
    raw = os.environ.get("SECOPS_LLM_PRICES", "").strip()
    if not raw:
        return {}
    try:
        table = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("SECOPS_LLM_PRICES 不是合法 JSON") from exc
    if not isinstance(table, dict):
        raise ValueError("SECOPS_LLM_PRICES 必须是 model -> 价格对象")
    return table


def resolve_prices(
    model: str,
    input_price: float | None = None,
    output_price: float | None = None,
) -> tuple[float, float, bool]:
    """返回 (input_per_m, output_per_m, 是否有价格配置)。"""
    if input_price is not None or output_price is not None:
        return float(input_price or 0.0), float(output_price or 0.0), True

    entry = load_price_table().get(model) or {}
    input_value = entry.get("input")
    output_value = entry.get("output")
    if input_value is not None or output_value is not None:
        return float(input_value or 0.0), float(output_value or 0.0), True

    input_value = _env_float("SECOPS_LLM_INPUT_PRICE_PER_M")
    output_value = _env_float("SECOPS_LLM_OUTPUT_PRICE_PER_M")
    if input_value is None and output_value is None:
        return 0.0, 0.0, False
    return float(input_value or 0.0), float(output_value or 0.0), True


def estimate_cost(
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    input_price: float | None = None,
    output_price: float | None = None,
) -> float:
    input_per_m, output_per_m, _priced = resolve_prices(
        model, input_price, output_price
    )
    return round(
        (prompt_tokens * input_per_m + completion_tokens * output_per_m)
        / 1_000_000,
        6,
    )
