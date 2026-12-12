"""MCP-Guard 适配器测试（mock /api/gateway/check）。"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from secops.app import build_app
from secops.agent.tools.guard import GuardedToolRegistry, MCPGuardClient, ToolDenied
from secops.domain.security.tools import ToolRegistry

ACTION = {"action_id": "block_ip-1", "kind": "block_ip", "target": "203.0.113.5"}


class _Handler(BaseHTTPRequestHandler):
    allow = True
    approval_required = False

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(length)
        body = json.dumps(
            {
                "allowed": self.allow,
                "decision": "ALLOW" if self.allow else "REQUIRE_APPROVAL",
                "reason": "" if self.allow else "approval required",
                "approval_required": self.approval_required,
            }
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        return


@pytest.fixture()
def guard_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def test_guard_allows_and_executes(tmp_path, guard_server):
    _Handler.allow = True
    app = build_app(str(tmp_path / "s.db"), str(tmp_path / "c.db"))
    try:
        registry = GuardedToolRegistry(
            ToolRegistry(app.store), MCPGuardClient(guard_server)
        )
        result = registry.execute_action(
            "CASE-1", ACTION, "CASE-1:block_ip-1", approval={"approved": True}
        )
        assert result["executed"] is True
        assert app.store.action_count("CASE-1") == 1
    finally:
        app.close()


def test_guard_denies_and_does_not_execute(tmp_path, guard_server):
    _Handler.allow = False
    _Handler.approval_required = False
    app = build_app(str(tmp_path / "s.db"), str(tmp_path / "c.db"))
    try:
        registry = GuardedToolRegistry(
            ToolRegistry(app.store), MCPGuardClient(guard_server)
        )
        with pytest.raises(ToolDenied):
            registry.execute_action(
                "CASE-2", ACTION, "CASE-2:block_ip-1", approval={"approved": True}
            )
        assert app.store.action_count("CASE-2") == 0
    finally:
        app.close()


def test_guard_accepts_local_approval(tmp_path, guard_server):
    _Handler.allow = False
    _Handler.approval_required = True
    app = build_app(str(tmp_path / "s.db"), str(tmp_path / "c.db"))
    try:
        registry = GuardedToolRegistry(
            ToolRegistry(app.store), MCPGuardClient(guard_server)
        )
        result = registry.execute_action(
            "CASE-3", ACTION, "CASE-3:block_ip-1", approval={"approved": True}
        )
        assert result["executed"] is True
    finally:
        app.close()


def test_guard_requires_local_approval(tmp_path, guard_server):
    _Handler.allow = False
    _Handler.approval_required = True
    app = build_app(str(tmp_path / "s.db"), str(tmp_path / "c.db"))
    try:
        registry = GuardedToolRegistry(
            ToolRegistry(app.store), MCPGuardClient(guard_server)
        )
        with pytest.raises(ToolDenied):
            registry.execute_action(
                "CASE-4", ACTION, "CASE-4:block_ip-1", approval={"approved": False}
            )
    finally:
        app.close()
        _Handler.approval_required = False
