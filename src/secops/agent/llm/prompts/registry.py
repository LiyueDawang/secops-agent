"""提示词注册表：模板/版本/变量校验，避免 prompt 散落在代码里。

为什么需要它：
- prompt 是"代码资产"，改一版要能回滚、能对比效果；
- 变量缺失必须**在渲染时立刻报错**，而不是把 "{host}" 原样发给模型；
- A/B 实验需要稳定分流（同一 subject 永远进同一组），否则指标不可比。

边界：本模块只管模板与渲染，不调模型；对照评测入口由 eval 层调用。
"""

from __future__ import annotations

import hashlib
import string
from dataclasses import dataclass
from typing import Any, Iterable


class PromptError(ValueError):
    """模板不存在、变量缺失/多余、格式非法。"""


@dataclass(frozen=True)
class PromptTemplate:
    """一个版本的模板；version 用整数，便于排序取最新。"""

    name: str
    version: int
    template: str
    description: str = ""

    @property
    def variables(self) -> set[str]:
        """从模板里解析出占位变量（忽略格式化说明符）。"""
        fields = set()
        for _, field, _, _ in string.Formatter().parse(self.template):
            if field:
                fields.add(field.split(".")[0].split("[")[0])
        return fields


class PromptRegistry:
    def __init__(self) -> None:
        self._by_name: dict[str, dict[int, PromptTemplate]] = {}

    def register(self, template: PromptTemplate) -> None:
        """注册一个版本；同名同版本重复注册直接报错（防止静默覆盖）。"""
        versions = self._by_name.setdefault(template.name, {})
        if template.version in versions:
            raise PromptError(
                f"prompt {template.name} 版本 {template.version} 已存在"
            )
        versions[template.version] = template

    def get(self, name: str, version: int | None = None) -> PromptTemplate:
        """取指定版本；version=None 取最新。"""
        versions = self._by_name.get(name)
        if not versions:
            raise PromptError(f"prompt 不存在: {name}")
        if version is None:
            version = max(versions)
        if version not in versions:
            raise PromptError(f"prompt {name} 没有版本 {version}")
        return versions[version]

    def render(
        self, name: str, variables: dict[str, Any], version: int | None = None
    ) -> str:
        """渲染模板；缺变量/多变量都报错（多变量通常是拼写错误）。"""
        template = self.get(name, version)
        provided = set(variables)
        missing = template.variables - provided
        extra = provided - template.variables
        if missing:
            raise PromptError(f"prompt {name} 缺变量: {sorted(missing)}")
        if extra:
            raise PromptError(f"prompt {name} 多了未使用变量: {sorted(extra)}")
        return template.template.format(**variables)

    def versions(self, name: str) -> list[int]:
        return sorted(self._by_name.get(name, {}))


def stable_variant(subject: str, variants: Iterable[str]) -> str:
    """按 subject 稳定分流到某个 variant（同一 subject 永远同一组）。"""
    options = list(variants)
    if not options:
        raise PromptError("variants 不能为空")
    digest = hashlib.sha256(subject.encode("utf-8")).hexdigest()
    return options[int(digest, 16) % len(options)]
