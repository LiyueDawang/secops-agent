"""一次性迁移脚本：三层重构（agent / domain / platform）+ import 重写。

做完后由 git 提交；脚本本身迁移结束可删。
用法：python scripts/refactor_v2.py  （在项目根目录）
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "secops"

# old path (相对 src/secops) -> new path
MOVES: dict[str, str] = {
    # agent/runtime
    "runtime/__init__.py": "agent/runtime/__init__.py",
    "runtime/port.py": "agent/runtime/port.py",
    "runtime/langgraph_runtime.py": "agent/runtime/langgraph_runtime.py",
    # agent/tools (mcp_gateway 整体迁入)
    "mcp_gateway/__init__.py": "agent/tools/__init__.py",
    "mcp_gateway/approval.py": "agent/tools/approval.py",
    "mcp_gateway/client.py": "agent/tools/client.py",
    "mcp_gateway/guard.py": "agent/tools/guard.py",
    "mcp_gateway/registry.py": "agent/tools/registry.py",
    "mcp_gateway/tools_server.py": "agent/tools/tools_server.py",
    # agent/memory
    "agents/triage/memory.py": "agent/memory/case_memory.py",
    # agent/rag
    "knowledge/__init__.py": "agent/rag/__init__.py",
    "knowledge/vector.py": "agent/rag/vector.py",
    "knowledge/embeddings.py": "agent/rag/embeddings.py",
    "knowledge/pgvector.py": "agent/rag/pgvector.py",
    "knowledge/rrf.py": "agent/rag/rrf.py",
    "knowledge/query_expansion.py": "agent/rag/query_expansion.py",
    "knowledge/chunking.py": "agent/rag/chunking.py",
    "knowledge/runbooks.jsonl": "agent/rag/runbooks.jsonl",
    # agent/eval
    "eval/__init__.py": "agent/eval/__init__.py",
    "eval/metrics.py": "agent/eval/metrics.py",
    "eval/agent.py": "agent/eval/agent.py",
    "eval/retrieval.py": "agent/eval/retrieval.py",
    "eval/cli.py": "agent/eval/cli.py",
    # agent/guardrails
    "cancellation.py": "agent/guardrails/cancellation.py",
    # agent/observability
    "tracing.py": "agent/observability/tracing.py",
    "observability.py": "agent/observability/observability.py",
    # agent/llm
    "llm/__init__.py": "agent/llm/__init__.py",
    "llm/pricing.py": "agent/llm/pricing.py",
    "llm/calibrate.py": "agent/llm/calibrate.py",
    # domain/security/workflow
    "agents/triage/__init__.py": "domain/security/workflow/__init__.py",
    "agents/triage/state.py": "domain/security/workflow/state.py",
    "agents/triage/classifier.py": "domain/security/workflow/classifier.py",
    "agents/triage/nodes.py": "domain/security/workflow/nodes.py",
    "agents/triage/graph.py": "domain/security/workflow/graph.py",
    "agents/triage/service.py": "domain/security/workflow/service.py",
    # domain/security/ingest
    "ingest/__init__.py": "domain/security/ingest/__init__.py",
    "ingest/wazuh.py": "domain/security/ingest/wazuh.py",
    "ingest/collector.py": "domain/security/ingest/collector.py",
    "ingest/replay.py": "domain/security/ingest/replay.py",
    "ingest/cli.py": "domain/security/ingest/cli.py",
    # domain/security/compliance
    "compliance/__init__.py": "domain/security/compliance/__init__.py",
    "compliance/catalog.py": "domain/security/compliance/catalog.py",
    "compliance/mapping.py": "domain/security/compliance/mapping.py",
    # domain/security/tools（从 tooling 拆过来）
    "tooling/__init__.py": "domain/security/tools/__init__.py",
    "tooling/builtin.py": "domain/security/tools/builtin.py",
    "tooling/fixtures.py": "domain/security/tools/fixtures.py",
    # platform
    "store.py": "platform/store.py",
    "audit.py": "platform/audit.py",
    "models.py": "platform/models.py",
    "worker.py": "platform/worker.py",
    "auth/__init__.py": "platform/auth/__init__.py",
    "auth/passwords.py": "platform/auth/passwords.py",
    "auth/tokens.py": "platform/auth/tokens.py",
    "auth/deps.py": "platform/auth/deps.py",
    "auth/cli.py": "platform/auth/cli.py",
    "api/__init__.py": "platform/api/__init__.py",
    "api/app.py": "platform/api/app.py",
    "api/main.py": "platform/api/main.py",
    "api/__main__.py": "platform/api/__main__.py",
    "api/sweep.py": "platform/api/sweep.py",
}

# 目录级迁移（static 文件、迁移脚本）
DIR_MOVES = {
    "api/static": "platform/api/static",
    "migrations": "platform/migrations",
}

# 旧模块前缀 -> 新模块前缀（长的放前面，按最长匹配）
PREFIX_MAP = [
    ("secops.agents.triage.memory", "secops.agent.memory.case_memory"),
    ("secops.agents.triage", "secops.domain.security.workflow"),
    ("secops.mcp_gateway", "secops.agent.tools"),
    ("secops.tooling", "secops.domain.security.tools"),
    ("secops.knowledge", "secops.agent.rag"),
    ("secops.eval", "secops.agent.eval"),
    ("secops.cancellation", "secops.agent.guardrails.cancellation"),
    ("secops.tracing", "secops.agent.observability.tracing"),
    ("secops.observability", "secops.agent.observability.observability"),
    ("secops.llm", "secops.agent.llm"),
    ("secops.ingest", "secops.domain.security.ingest"),
    ("secops.compliance", "secops.domain.security.compliance"),
    ("secops.runtime", "secops.agent.runtime"),
    ("secops.store", "secops.platform.store"),
    ("secops.audit", "secops.platform.audit"),
    ("secops.models", "secops.platform.models"),
    ("secops.worker", "secops.platform.worker"),
    ("secops.auth", "secops.platform.auth"),
    ("secops.api", "secops.platform.api"),
]

IMPORT_FROM = re.compile(r"^(?P<indent>\s*)from (?P<dots>\.*)(?P<mod>[A-Za-z_][\w.]*)? import (?P<names>.+)$")
IMPORT_PLAIN = re.compile(r"^(?P<indent>\s*)import (?P<mod>secops[\w.]*)(?P<tail>.*)$")
IMPORT_REL_PLAIN = re.compile(r"^(?P<indent>\s*)import (?P<dots>\.+)(?P<mod>[\w.]*)(?P<tail>.*)$")


def module_path(rel: str) -> str:
    """相对 src/secops 的文件路径 → 模块名。"""
    p = rel.replace("\\", "/")
    if p.endswith(".py"):
        p = p[:-3]
    if p.endswith("/__init__"):
        p = p[: -len("/__init__")]
    return "secops." + p.replace("/", ".")


def map_module(mod: str) -> str:
    for old, new in PREFIX_MAP:
        if mod == old or mod.startswith(old + "."):
            return new + mod[len(old):]
    return mod


def resolve_relative(file_rel: str, dots: str, mod: str) -> str:
    """把相对 import 解析成旧绝对模块名。

    注意 __init__.py：module_path() 返回的已经是包名，不能再 rsplit 掉一级；
    普通模块才需要去掉模块名得到所在包。
    """
    p = file_rel.replace("\\", "/")
    full = module_path(p)
    if p.endswith("__init__.py"):
        pkg = full
    else:
        pkg = full.rsplit(".", 1)[0]
    level = len(dots)
    parts = pkg.split(".")
    if level > 1:
        parts = parts[: -(level - 1)]
    base = ".".join(parts)
    return f"{base}.{mod}" if mod else base


def rewrite_file(path: Path, old_rel: str) -> bool:
    changed = False
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    out: list[str] = []
    for line in lines:
        m = IMPORT_FROM.match(line)
        if m:
            dots, mod, names = m.group("dots"), m.group("mod") or "", m.group("names")
            if dots:
                old_mod = resolve_relative(old_rel, dots, mod)
                new_mod = map_module(old_mod)
                new_line = f"{m.group('indent')}from {new_mod} import {names.strip()}\n"
            else:
                new_mod = map_module(mod)
                new_line = line if new_mod == mod else f"{m.group('indent')}from {new_mod} import {names.strip()}\n"
            if new_line != line:
                changed = True
            out.append(new_line)
            continue
        m = IMPORT_PLAIN.match(line)
        if m:
            mod = m.group("mod")
            new_mod = map_module(mod)
            new_line = line if new_mod == mod else f"{m.group('indent')}import {new_mod}{m.group('tail')}\n"
            if new_line != line:
                changed = True
            out.append(new_line)
            continue
        out.append(line)
    if changed:
        path.write_text("".join(out), encoding="utf-8")
    return changed


def main() -> int:
    # 1) git mv 文件
    for old, new in MOVES.items():
        src = SRC / old
        dst = SRC / new
        if not src.exists():
            print(f"skip missing: {old}")
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            print(f"target exists, skip: {new}")
            continue
        subprocess.run(["git", "mv", str(src), str(dst)], cwd=ROOT, check=True)
    for old, new in DIR_MOVES.items():
        src = SRC / old
        dst = SRC / new
        if not src.exists():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "mv", str(src), str(dst)], cwd=ROOT, check=True)

    # 旧的 agents 包只承载 triage，triage 搬走后删除（保留 `agents` 目录没问题）
    legacy_agents_init = SRC / "agents" / "__init__.py"
    if legacy_agents_init.exists():
        subprocess.run(["git", "rm", "-f", str(legacy_agents_init)], cwd=ROOT, check=True)

    # 2) 新包 __init__.py
    new_inits = {
        "agent/__init__.py": '"""可复用 Agent 执行层（runtime/tools/memory/rag/eval/guardrails/observability/llm）。"""\n',
        "agent/memory/__init__.py": '"""记忆层：store-backed 历史案件记忆。"""\n',
        "agent/guardrails/__init__.py": '"""护栏层：取消、预算、审批闸门策略。"""\n',
        "agent/observability/__init__.py": '"""可观测层：运行轨迹与 OpenTelemetry span。"""\n',
        "domain/__init__.py": '"""业务域层（安全运营场景适配）。"""\n',
        "domain/security/__init__.py": '"""安全运营域：接入、分诊工作流、合规、域工具。"""\n',
        "platform/__init__.py": '"""平台支撑层：存储、审计、认证、API、worker。"""\n',
    }
    for rel, body in new_inits.items():
        path = SRC / rel
        if not path.exists():
            path.write_text(body, encoding="utf-8")

    # 3) 重写 import：所有 src 文件（用自身路径解析相对 import）、tests、demo.py
    old_by_new = {new: old for old, new in MOVES.items()}
    targets: list[tuple[Path, str]] = []
    for path in sorted((ROOT / "src" / "secops").rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        targets.append((path, old_by_new.get(rel, rel)))
    for path in sorted((ROOT / "tests").glob("*.py")):
        targets.append((path, "tests/" + path.name))
    targets.append((ROOT / "demo.py", "demo.py"))

    total = 0
    for path, rel in targets:
        if rewrite_file(path, rel):
            total += 1
    print(f"rewritten files: {total}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
