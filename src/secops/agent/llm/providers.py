"""模型 provider 抽象：把"接哪家模型"从业务代码里抽出来。

支持预设：openai / deepseek（OpenAI 兼容）、ollama（本地）、vllm（自建）。
环境变量覆盖优先级：单项覆盖 > provider 预设默认值。

边界：只做配置解析，不发起请求、不校验 key 有效性；调用方（分类器/校准 CLI）
拿到 None key 时应明确失败，而不是偷偷用别的凭证。
"""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class ProviderConfig:
    """一个 provider 的完整配置（不含密钥本身，只记环境变量名）。"""

    name: str
    base_url: str
    model: str
    api_key_env: str
    supports_streaming: bool = True


PRESETS: dict[str, ProviderConfig] = {
    "openai": ProviderConfig("openai", "https://api.openai.com/v1", "gpt-4o-mini", "SECOPS_LLM_API_KEY"),
    "deepseek": ProviderConfig("deepseek", "https://api.deepseek.com/v1", "deepseek-chat", "SECOPS_LLM_API_KEY"),
    "ollama": ProviderConfig("ollama", "http://127.0.0.1:11434/v1", "llama3.1", "", supports_streaming=True),
    "vllm": ProviderConfig("vllm", "http://127.0.0.1:8000/v1", "Qwen/Qwen2.5-7B-Instruct", "", supports_streaming=True),
}


def from_env(environ: dict[str, str] | None = None) -> ProviderConfig:
    """解析 provider：SECOPS_LLM_PROVIDER 选预设，base_url/model 可覆盖。

    未知 provider 回退 openai（并在配置里保留原名，方便日志排查）。
    """
    env = environ if environ is not None else os.environ
    name = (env.get("SECOPS_LLM_PROVIDER") or "openai").lower()
    preset = PRESETS.get(name, PRESETS["openai"])
    return ProviderConfig(
        name=name,
        base_url=(env.get("SECOPS_LLM_BASE_URL") or preset.base_url).rstrip("/"),
        model=env.get("SECOPS_LLM_MODEL") or preset.model,
        api_key_env=preset.api_key_env,
        supports_streaming=preset.supports_streaming,
    )


def resolve_api_key(config: ProviderConfig, environ: dict[str, str] | None = None) -> str | None:
    """读 key：provider 指定的环境变量；本地 provider 无 key 也合法。"""
    env = environ if environ is not None else os.environ
    if not config.api_key_env:
        return None
    return env.get(config.api_key_env) or None
