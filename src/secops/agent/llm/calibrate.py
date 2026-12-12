"""真实 LLM 计费校准：调用 OpenAI 兼容接口，读 provider usage，算成本。

    python -m secops.agent.llm.calibrate \
        --base-url https://api.deepseek.com/v1 \
        --model deepseek-chat --runs 3

没有 key 时退出码 2，不会偷偷用别的凭证。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Sequence

from secops.agent.llm.pricing import resolve_prices


class CalibrationError(RuntimeError):
    pass


def calibrate_endpoint(
    base_url: str,
    api_key: str,
    model: str,
    runs: int = 3,
    timeout: float = 30.0,
    input_price: float | None = None,
    output_price: float | None = None,
) -> dict[str, Any]:
    if not api_key:
        raise CalibrationError("缺少 API key：--api-key 或 SECOPS_LLM_API_KEY")
    if runs < 1:
        raise CalibrationError("runs 必须 >= 1")

    input_per_m, output_per_m, priced = resolve_prices(
        model, input_price, output_price
    )
    samples = []
    for index in range(runs):
        body = {
            "model": model,
            "temperature": 0,
            "max_tokens": 16,
            "messages": [
                {
                    "role": "user",
                    "content": f"这是计费校准请求 {index + 1}：只回复 OK。",
                }
            ],
        }
        request = urllib.request.Request(
            base_url.rstrip("/") + "/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise CalibrationError(f"HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise CalibrationError(f"请求失败: {exc.reason}") from exc

        usage = data.get("usage") or {}
        prompt_tokens = int(usage.get("prompt_tokens") or 0)
        completion_tokens = int(usage.get("completion_tokens") or 0)
        total_tokens = int(
            usage.get("total_tokens") or prompt_tokens + completion_tokens
        )
        if prompt_tokens == 0 and completion_tokens == 0:
            raise CalibrationError("provider 响应里没有 usage")

        cost = round(
            (prompt_tokens * input_per_m + completion_tokens * output_per_m)
            / 1_000_000,
            6,
        )
        samples.append(
            {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": total_tokens,
                "cost_usd": cost,
            }
        )

    prompt_total = sum(sample["prompt_tokens"] for sample in samples)
    completion_total = sum(sample["completion_tokens"] for sample in samples)
    total_tokens = sum(sample["total_tokens"] for sample in samples)
    return {
        "model": model,
        "base_url": base_url,
        "runs": runs,
        "prompt_tokens": prompt_total,
        "completion_tokens": completion_total,
        "total_tokens": total_tokens,
        "cost_usd": round(
            (prompt_total * input_per_m + completion_total * output_per_m)
            / 1_000_000,
            6,
        ),
        "input_price_per_m": input_per_m,
        "output_price_per_m": output_per_m,
        "priced": priced,
        "samples": samples,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OpenAI 兼容接口计费校准")
    parser.add_argument(
        "--base-url",
        default=os.environ.get("SECOPS_LLM_BASE_URL", "https://api.deepseek.com/v1"),
    )
    parser.add_argument(
        "--model", default=os.environ.get("SECOPS_LLM_MODEL", "deepseek-chat")
    )
    parser.add_argument(
        "--api-key",
        default=os.environ.get("SECOPS_LLM_API_KEY")
        or os.environ.get("DEEPSEEK_API_KEY"),
    )
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--input-price", type=float, default=None)
    parser.add_argument("--output-price", type=float, default=None)
    parser.add_argument("--json-out", default="data/llm-calibration.json")
    args = parser.parse_args(argv)

    if not args.api_key:
        print(
            "缺少 API key：设置 SECOPS_LLM_API_KEY / DEEPSEEK_API_KEY，或传 --api-key",
            file=sys.stderr,
        )
        return 2

    try:
        report = calibrate_endpoint(
            args.base_url,
            args.api_key,
            args.model,
            runs=args.runs,
            input_price=args.input_price,
            output_price=args.output_price,
        )
    except CalibrationError as exc:
        print(f"校准失败：{exc}", file=sys.stderr)
        return 1

    if args.json_out:
        Path(args.json_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json_out).write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

