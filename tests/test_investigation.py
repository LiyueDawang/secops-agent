"""调查子图测试：ReAct 取证、结论规则、A2A handoff、主链接入开关。"""

from __future__ import annotations

from secops.agent.a2a import HandoffContract
from secops.app import build_app
from secops.domain.security.workflow.investigation import (
    make_investigation_handler,
    run_investigation,
)

FIM = {
    "rule": "fim_tamper",
    "host": "db-01",
    "src_ip": "198.51.100.23",
    "severity_hint": "high",
    "path": "/etc/passwd",
}


class FakeTools:
    def asset_lookup(self, host):
        return {"host": host, "criticality": "high", "owner": "dba"}

    def ioc_reputation(self, ip):
        return {"reputation": "malicious", "tags": ["c2"], "source": "feed"}


def test_run_investigation_uses_react_and_concludes_high_risk():
    result = run_investigation(FakeTools(), FIM)
    assert result["status"] == "completed"
    assert result["risk"] == "high"
    assert "重要度=high" in result["conclusion"]
    actions = [item["action"] for item in result["evidence"]]
    assert actions == ["asset_lookup", "ioc_reputation"]


def test_investigation_handoff_returns_artifact():
    contract = HandoffContract()
    contract.register("investigate.case", make_investigation_handler(FakeTools()))
    task = contract.delegate(
        "inv:1", "db-01", "investigate.case", {"alert": FIM}
    )
    assert task.state == "completed"
    data = task.artifacts[0].parts[0].data
    assert data["risk"] == "high"


def test_main_graph_handoff_disabled_by_default(tmp_path, monkeypatch):
    monkeypatch.delenv("SECOPS_INVESTIGATION", raising=False)
    app = build_app(str(tmp_path / "store.db"), str(tmp_path / "ckpt.db"))
    try:
        result = app.service.open_case("INC-INV-OFF", "t1", FIM)
        assert "investigation" not in result.values["plan"]
    finally:
        app.close()


def test_main_graph_handoff_enabled_by_env(tmp_path, monkeypatch):
    monkeypatch.setenv("SECOPS_INVESTIGATION", "1")
    app = build_app(str(tmp_path / "store.db"), str(tmp_path / "ckpt.db"))
    try:
        result = app.service.open_case("INC-INV-ON", "t1", FIM)
        investigation = result.values["plan"]["investigation"]
        assert investigation["state"] == "completed"
        assert investigation["artifacts"][0]["parts"][0]["data"]["risk"] == "high"
        assert result.values["plan"]["handoff"]["skill"] == "investigate.case"
    finally:
        app.close()
