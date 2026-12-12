"""prompt registry 与 provider 抽象测试。"""

from __future__ import annotations

import pytest

from secops.agent.llm.prompts import DEFAULT_REGISTRY, PromptRegistry, PromptTemplate
from secops.agent.llm.prompts.registry import PromptError, stable_variant
from secops.agent.llm.providers import from_env, resolve_api_key


def test_render_default_prompt_with_variables():
    text = DEFAULT_REGISTRY.render(
        "classify_alert",
        {"alert": "ssh", "asset": "web-01", "intel": "malicious"},
    )
    assert "ssh" in text and "web-01" in text
    assert '"severity"' in text  # 字面量 JSON 花括号没有被 format 吃掉


def test_render_rejects_missing_and_extra_variables():
    with pytest.raises(PromptError) as exc:
        DEFAULT_REGISTRY.render("classify_alert", {"alert": "x", "asset": "y"})
    assert "缺变量" in str(exc.value)

    with pytest.raises(PromptError) as exc:
        DEFAULT_REGISTRY.render(
            "classify_alert",
            {"alert": "x", "asset": "y", "intel": "z", "typo": "w"},
        )
    assert "未使用变量" in str(exc.value)


def test_unknown_prompt_and_version_errors():
    with pytest.raises(PromptError):
        DEFAULT_REGISTRY.render("nope", {})
    with pytest.raises(PromptError):
        DEFAULT_REGISTRY.get("classify_alert", version=99)


def test_register_versions_and_latest_selection():
    registry = PromptRegistry()
    registry.register(PromptTemplate("p", 1, "v1 {x}"))
    registry.register(PromptTemplate("p", 2, "v2 {x}"))
    assert registry.versions("p") == [1, 2]
    assert registry.render("p", {"x": "a"}) == "v2 a"
    assert registry.render("p", {"x": "a"}, version=1) == "v1 a"
    with pytest.raises(PromptError):
        registry.register(PromptTemplate("p", 2, "dup"))


def test_stable_variant_assignment():
    first = stable_variant("case-1", ["a", "b", "c"])
    assert first == stable_variant("case-1", ["a", "b", "c"])
    assert first in {"a", "b", "c"}


def test_provider_presets_and_overrides():
    cfg = from_env({"SECOPS_LLM_PROVIDER": "deepseek"})
    assert cfg.base_url == "https://api.deepseek.com/v1"
    assert cfg.model == "deepseek-chat"

    cfg = from_env(
        {
            "SECOPS_LLM_PROVIDER": "ollama",
            "SECOPS_LLM_BASE_URL": "http://host.docker.internal:11434/v1",
            "SECOPS_LLM_MODEL": "qwen2.5:7b",
        }
    )
    assert cfg.base_url.endswith("11434/v1")
    assert cfg.model == "qwen2.5:7b"
    assert resolve_api_key(cfg, {}) is None  # 本地 provider 无需 key


def test_provider_unknown_falls_back_to_openai():
    cfg = from_env({"SECOPS_LLM_PROVIDER": "made-up"})
    assert cfg.name == "made-up"
    assert cfg.base_url == "https://api.openai.com/v1"


def test_resolve_api_key_reads_named_env():
    cfg = from_env({"SECOPS_LLM_PROVIDER": "deepseek"})
    assert resolve_api_key(cfg, {"SECOPS_LLM_API_KEY": "sk-test"}) == "sk-test"
    assert resolve_api_key(cfg, {}) is None
