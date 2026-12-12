"""分层依赖测试：agent/ 与 platform/ 不得直接 import domain/。

失败信息会直接列出违规文件与行号；修复方式见 docs/开发方案-v2.md §3。
"""

from __future__ import annotations

import sys
from pathlib import Path

# 扫描器放在 scripts/ 下（CI 与本地共用同一份实现）
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from check_layering import violations  # noqa: E402


def test_no_agent_or_platform_imports_domain():
    found = violations(ROOT)
    assert found == [], "分层违规：\n" + "\n".join(
        f"{path}:{line} -> {module}" for path, line, module in found
    )
