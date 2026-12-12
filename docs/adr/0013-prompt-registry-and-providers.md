# ADR-0013 Prompt registry 与 LLM provider 抽象

## 背景
Prompt 内联在代码里无法版本化/对比；模型接入只有 OpenAI 兼容一种写法。
题库"提示词工程（16）""模型选择与部署（49）"都指向这两层。

## 决策
- `agent/llm/prompts/`：`PromptTemplate(name, version, template)`；
  `PromptRegistry.render` 严格校验变量（缺失/多余都报错）；
  字面量花括号用 `{{}}`；`stable_variant` 按 subject 稳定分流做 A/B。
- `agent/llm/providers.py`：provider 预设 openai/deepseek/ollama/vllm，
  `SECOPS_LLM_PROVIDER` + 单项覆盖；`resolve_api_key` 不偷用别的凭证。

## 取舍
不做 prompt 运行时热加载/远程配置；版本化以代码 + 评测回归为准。
provider 只做配置解析，真实调用仍在分类器/校准 CLI。

## 验证
`tests/test_prompts_providers.py`（渲染校验/版本/AB/provider/密钥）。
