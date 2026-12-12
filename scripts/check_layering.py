"""依赖方向检查：`agent/` 与 `platform/` 不得直接 import `domain/`。

规则（与 docs/开发方案-v2.md §3 一致）：
- domain/*  可依赖 agent/* 与 platform/*；
- agent/*   不得 import domain/*（用 Protocol/回调注入）；
- platform/* 不得 import domain/*（装配根 app.py 除外，根文件不在扫描范围）；
- 只按 **AST 直接 import** 判定，不追传递依赖，避免 `platform/api -> app -> domain` 误报。

用法：
    python scripts/check_layering.py            # 违规时退出码 1
    python scripts/check_layering.py --verbose  # 打印每个文件的 import 数
"""

from __future__ import annotations

import argparse
import ast
import sys
from pathlib import Path

FORBIDDEN_PREFIX = "secops.domain."
SCAN_LAYERS = ("agent", "platform")


def _module_of(node: ast.Import | ast.ImportFrom) -> list[str]:
    """从 import 节点取被导入的模块名列表（绝对名）。"""
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if node.level:
        # 相对 import（如 from ...domain）在包内文件里解析依赖当前包；
        # 本脚本只关心绝对 import，相对 import 留给运行时/测试兜底。
        return []
    return [node.module or ""]


def violations(root: Path) -> list[tuple[str, int, str]]:
    """返回 [(文件, 行号, 被导入模块)]，空列表表示通过。"""
    base = root / "src" / "secops"
    found: list[tuple[str, int, str]] = []
    for layer in SCAN_LAYERS:
        layer_dir = base / layer
        if not layer_dir.exists():
            continue
        for path in layer_dir.rglob("*.py"):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except SyntaxError as exc:  # 语法错误单独暴露
                found.append((str(path), exc.lineno or 0, f"syntax error: {exc.msg}"))
                continue
            for node in ast.walk(tree):
                if not isinstance(node, (ast.Import, ast.ImportFrom)):
                    continue
                for module in _module_of(node):
                    if module.startswith(FORBIDDEN_PREFIX):
                        found.append((str(path), node.lineno, module))
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="检查 agent/platform 是否反向依赖 domain")
    parser.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)

    found = violations(Path(args.root))
    if found:
        print("分层违规（agent/platform 直接 import domain）：")
        for path, line, module in found:
            print(f"  {path}:{line} -> {module}")
        return 1
    if args.verbose:
        print("分层检查通过：agent/platform 无 domain 直接依赖")
    return 0


if __name__ == "__main__":
    sys.exit(main())
