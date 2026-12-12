"""MCP 工具网关测试：stdio 往返、审批令牌、分诊全流程。"""

from __future__ import annotations

import os
import sys

import pytest

from secops.app import build_app
from secops.agent.tools.approval import issue_approval, verify_approval
from secops.agent.tools.client import MCPToolClient, MCPToolError

SECRET = "test-mcp-secret"
SSH = {
    "rule": "ssh_bruteforce",
    "host": "web-01",
    "src_ip": "172.19.0.4",
    "severity_hint": "high",
    "frequency": 8,
}


@pytest.fixture(scope="module")
def client():
    os.environ["SECOPS_TOOL_SECRET"] = SECRET
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    instance = MCPToolClient(
        sys.executable, ["-m", "secops.domain.security.tools.server"], env=env
    ).start()
    yield instance
    instance.close()
    os.environ.pop("SECOPS_TOOL_SECRET", None)


def test_read_tools_roundtrip(client):
    asset = client.call_tool("asset_lookup", {"host": "web-01"})
    assert asset["criticality"] == "high"

    intel = client.call_tool("ioc_reputation", {"ip": "203.0.113.5"})
    assert intel["reputation"] == "malicious"


def test_block_ip_without_token_is_denied(client):
    with pytest.raises(MCPToolError):
        client.call_tool(
            "block_ip",
            {
                "ip": "203.0.113.5",
                "case_id": "c1",
                "idem_key": "c1:a1",
                "approval_token": "bad-token",
            },
        )


def test_block_ip_with_valid_token(client):
    token = issue_approval("c1", "block_ip", "203.0.113.5")
    result = client.call_tool(
        "block_ip",
        {
            "ip": "203.0.113.5",
            "case_id": "c1",
            "idem_key": "c1:a1",
            "approval_token": token,
        },
    )
    assert result["executed"] is True
    assert result["target"] == "203.0.113.5"


def test_token_is_bound_to_case_tool_and_target():
    token = issue_approval("c1", "block_ip", "203.0.113.5")

    ok, _ = verify_approval(token, "c1", "block_ip", "203.0.113.5")
    assert ok is True

    assert verify_approval(token, "c2", "block_ip", "203.0.113.5")[0] is False
    assert verify_approval(token, "c1", "isolate_host", "203.0.113.5")[0] is False
    assert verify_approval(token, "c1", "block_ip", "198.51.100.23")[0] is False

    expired = issue_approval("c1", "block_ip", "203.0.113.5", ttl_seconds=-1)
    assert verify_approval(expired, "c1", "block_ip", "203.0.113.5")[0] is False


def test_mcp_triage_flow(tmp_path):
    os.environ["SECOPS_TOOL_SECRET"] = SECRET
    app = build_app(
        str(tmp_path / "store.db"),
        str(tmp_path / "ckpt.db"),
        tool_transport="mcp",
    )
    try:
        interrupted = app.service.open_case("INC-MCP-1", "t1", SSH)
        assert interrupted.status == "interrupted"

        resumed = app.service.decide("INC-MCP-1", True, approver="alice")
        assert resumed.values["status"] == "contained"
        assert resumed.values["action_result"]["executed"] is True
        assert app.store.action_count("INC-MCP-1") == 1

        ok, error = app.auditor.verify()
        assert ok, error
    finally:
        app.close()


def test_mcp_registry_denies_without_approval(tmp_path):
    os.environ["SECOPS_TOOL_SECRET"] = SECRET
    app = build_app(
        str(tmp_path / "store.db"),
        str(tmp_path / "ckpt.db"),
        tool_transport="mcp",
    )
    try:
        action = {
            "action_id": "block_ip-1",
            "kind": "block_ip",
            "target": "203.0.113.5",
            "risk": "high",
        }
        result = app.tools.execute_action(
            "c-no-approval", action, "c-no-approval:block_ip-1", approval=None
        )
        assert result["executed"] is False
        assert app.store.action_count() == 0
    finally:
        app.close()
