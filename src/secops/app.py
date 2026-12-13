"""装配根：一次把 store / 审计链 / 工具 / 图 / 运行时接好。

测试和 CLI 都从这里进来，保证走的是同一条真实路径。
"""

from __future__ import annotations

import os
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.checkpoint.sqlite import SqliteSaver

from secops.domain.security.workflow.classifier import Classifier, classifier_from_env
from secops.domain.security.workflow.graph import build_triage_graph
from secops.domain.security.compliance import catalog, map_control
from secops.domain.security.tools import ToolRegistry
from secops.agent.memory.case_memory import CaseMemory
from secops.domain.security.workflow.service import TriageService
from secops.platform.audit import AuditChain
from secops.agent.guardrails.cancellation import CancelRegistry
from secops.agent.rag import load_default
from secops.agent.tools.client import MCPToolClient
from secops.agent.tools.guard import GuardedToolRegistry, MCPGuardClient
from secops.agent.tools.registry import MCPToolRegistry
from secops.agent.observability.observability import setup_telemetry
from secops.agent.runtime.langgraph_runtime import LangGraphRuntime
from secops.platform.store import Store
from secops.agent.observability.tracing import TraceRecorder


@dataclass
class App:
    store: Store
    auditor: AuditChain
    tools: ToolRegistry
    runtime: LangGraphRuntime
    service: TriageService
    graph: Any
    _checkpoint_conn: Any
    tool_client: Any = None
    cancels: Any = None
    knowledge: Any = None

    def close(self) -> None:
        if self.tool_client is not None:
            self.tool_client.close()
        if self._checkpoint_conn is not None:
            self._checkpoint_conn.close()
        self.store.close()


def build_app(
    database: str,
    checkpoint_path: str,
    classifier: Classifier | None = None,
    tool_transport: str | None = None,
    tracing: bool | None = None,
    knowledge: Any = None,
) -> App:
    """database 可以是 SQLite 文件路径，也可以是 SQLAlchemy URL（Postgres）。

    tool_transport: local（默认）或 mcp；也可用环境变量 SECOPS_TOOL_TRANSPORT。
    tracing: 默认开启；SECOPS_TRACING=0 可关闭。
    knowledge: 运行手册检索器；默认加载内置 BM25 知识库。
    """
    Path(checkpoint_path).parent.mkdir(parents=True, exist_ok=True)

    # 装配根注入合规映射：platform/store 不反向 import domain，保持分层单向
    store = Store(database, control_catalog=catalog, control_mapper=map_control)
    auditor = AuditChain(store)
    clf = classifier or classifier_from_env()
    kb = knowledge if knowledge is not None else load_default()
    tracing_enabled = (
        tracing
        if tracing is not None
        else os.environ.get("SECOPS_TRACING", "1") != "0"
    )
    tracer = TraceRecorder(store) if tracing_enabled else None
    cancels = CancelRegistry()
    setup_telemetry()

    transport = (tool_transport or os.environ.get("SECOPS_TOOL_TRANSPORT", "local")).lower()
    tool_client = None
    if transport == "mcp":
        env = dict(os.environ)
        env["PYTHONUTF8"] = "1"
        try:
            tool_client = MCPToolClient(
                sys.executable,
                ["-m", "secops.domain.security.tools.server"],
                env=env,
            ).start()
        except Exception:
            store.close()
            raise
        tools: ToolRegistry = MCPToolRegistry(tool_client, store)
    elif transport == "local":
        tools = ToolRegistry(store)
    else:
        store.close()
        raise ValueError(f"未知的 tool_transport: {transport}")

    guard_url = os.environ.get("SECOPS_MCP_GUARD_URL", "").strip()
    if guard_url:
        tools = GuardedToolRegistry(
            tools,
            MCPGuardClient(
                guard_url,
                token=os.environ.get("SECOPS_MCP_GUARD_TOKEN"),
            ),
        )

    # 调查子图 handoff：默认关闭（SECOPS_INVESTIGATION=1 开启），
    # 避免改变主链评测基线；开启后 decide=investigate 的案件会多一个 artifact
    investigator = None
    if os.environ.get("SECOPS_INVESTIGATION") == "1":
        from secops.agent.a2a import HandoffContract
        from secops.domain.security.workflow.investigation import (
            make_investigation_handler,
        )

        contract = HandoffContract()
        contract.register("investigate.case", make_investigation_handler(tools))

        def investigator(alert, asset=None, intel=None):  # noqa: ARG001 - 统一签名
            task = contract.delegate(
                task_id=f"inv:{alert.get('rule')}:{alert.get('host')}",
                context_id=str(alert.get("host") or "tenant"),
                skill_id="investigate.case",
                payload={"alert": alert, "asset": asset or {}, "intel": intel or {}},
            )
            return task.to_dict()

    checkpoint_conn = None
    if database.startswith(("postgresql://", "postgresql+psycopg2://", "postgresql+psycopg://")):
        dsn = (
            database.replace("postgresql+psycopg2://", "postgresql://")
            .replace("postgresql+psycopg://", "postgresql://")
        )
        checkpoint_conn = psycopg.connect(dsn, autocommit=True)
        checkpointer = PostgresSaver(checkpoint_conn)
        checkpointer.setup()
    else:
        checkpoint_conn = sqlite3.connect(checkpoint_path, check_same_thread=False)
        checkpointer = SqliteSaver(checkpoint_conn)

    graph = build_triage_graph(
        store=store,
        auditor=auditor,
        tools=tools,
        classifier=clf,
        checkpointer=checkpointer,
        tracer=tracer,
        guard=cancels,
        knowledge=kb,
        # 记忆节点默认接上：从 cases 表召回同租户相似终态案件，
        # 注入审批上下文与审计链；只读，不改变决策路径
        memory=CaseMemory(store),
        investigator=investigator,
    )
    runtime = LangGraphRuntime(graph)
    service = TriageService(
        runtime, store, auditor, tracer=tracer, cancels=cancels
    )

    return App(
        store=store,
        auditor=auditor,
        tools=tools,
        runtime=runtime,
        service=service,
        graph=graph,
        _checkpoint_conn=checkpoint_conn,
        tool_client=tool_client,
        cancels=cancels,
        knowledge=kb,
    )
