"""token/成本统计与预算。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from secops.platform.api.app import create_app
from secops.app import build_app
from secops.platform.auth.passwords import hash_password
from secops.agent.observability.tracing import TokenBudgetExceeded

LOW = {
    "rule": "port_scan_internal",
    "host": "pc-07",
    "src_ip": "10.0.0.8",
    "severity_hint": "low",
}
PASSWORD = "Passw0rd!"


class FakeUsageClassifier:
    name = "fake-usage"

    def __init__(self, total_tokens: int = 100, cost_usd: float = 0.001) -> None:
        self.total_tokens = total_tokens
        self.cost_usd = cost_usd

    def classify(self, alert, asset, intel):
        return {
            "severity": "low",
            "is_true_positive": False,
            "confidence": 0.5,
            "rationale": "fake",
            "classifier": self.name,
            "usage": {
                "prompt_tokens": 60,
                "completion_tokens": 40,
                "total_tokens": self.total_tokens,
                "cost_usd": self.cost_usd,
            },
        }


def test_trace_records_usage(tmp_path):
    app = build_app(
        str(tmp_path / "store.db"),
        str(tmp_path / "ckpt.db"),
        classifier=FakeUsageClassifier(),
    )
    try:
        app.service.open_case("INC-USAGE-1", "t1", LOW)
        run = app.store.get_run("INC-USAGE-1", "t1")
        assert run["total_tokens"] == 100
        assert run["prompt_tokens"] == 60
        assert run["completion_tokens"] == 40
        assert abs(run["cost_usd"] - 0.001) < 1e-9

        steps = app.store.get_run_steps("INC-USAGE-1")
        classify = next(step for step in steps if step["node"] == "classify")
        assert classify["total_tokens"] == 100
        assert abs(classify["cost_usd"] - 0.001) < 1e-9
    finally:
        app.close()


def test_token_budget_aborts_run(tmp_path, monkeypatch):
    monkeypatch.setenv("SECOPS_TOKEN_BUDGET", "50")
    app = build_app(
        str(tmp_path / "store.db"),
        str(tmp_path / "ckpt.db"),
        classifier=FakeUsageClassifier(),
    )
    try:
        with pytest.raises(TokenBudgetExceeded):
            app.service.open_case("INC-BUDGET-1", "t1", LOW)

        run = app.store.get_run("INC-BUDGET-1", "t1")
        assert run["status"] == "budget_exceeded"
        assert run["total_tokens"] == 100
        steps = app.store.get_run_steps("INC-BUDGET-1")
        assert any(step["status"] == "budget_exceeded" for step in steps)
    finally:
        app.close()


def test_usage_api(tmp_path):
    app = create_app(
        store_path=str(tmp_path / "store.db"),
        checkpoint_path=str(tmp_path / "ckpt.db"),
        sweep_interval=0,
        classifier=FakeUsageClassifier(),
    )
    with TestClient(app) as client:
        store = client.app.state.ctx.store
        store.create_user("admin", "t1", hash_password(PASSWORD), "admin")
        token = client.post(
            "/api/auth/login",
            json={"username": "admin", "password": PASSWORD},
        ).json()["token"]
        headers = {"Authorization": f"Bearer {token}"}

        created = client.post(
            "/api/cases", json={"case_id": "INC-USAGE-API", "alert": LOW}, headers=headers
        )
        assert created.status_code == 200

        usage = client.get("/api/usage", headers=headers).json()
        assert usage["runs"] == 1
        assert usage["total_tokens"] == 100
        assert usage["prompt_tokens"] == 60
        assert abs(usage["cost_usd"] - 0.001) < 1e-9
