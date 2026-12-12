"""认证与 RBAC 测试。"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from secops.platform.api.app import create_app
from secops.platform.auth.passwords import hash_password, verify_password
from secops.platform.auth.tokens import TokenError, issue_token, verify_token

PASSWORD = "Passw0rd!"
SSH = {
    "rule": "ssh_bruteforce",
    "host": "web-01",
    "src_ip": "172.19.0.4",
    "severity_hint": "high",
    "frequency": 8,
}
SCAN = {
    "rule": "port_scan_internal",
    "host": "pc-07",
    "src_ip": "10.0.0.8",
    "severity_hint": "low",
}


def test_password_hash_roundtrip():
    encoded = hash_password(PASSWORD)
    assert verify_password(PASSWORD, encoded) is True
    assert verify_password("wrong-password", encoded) is False


def test_token_roundtrip_and_expiry():
    token = issue_token("alice", "t1", "analyst")
    payload = verify_token(token)
    assert payload["sub"] == "alice"
    assert payload["tenant"] == "t1"
    assert payload["role"] == "analyst"

    expired = issue_token("alice", "t1", "analyst", ttl_seconds=-1)
    with pytest.raises(TokenError):
        verify_token(expired)


@pytest.fixture()
def app_client(tmp_path):
    app = create_app(
        store_path=str(tmp_path / "store.db"),
        checkpoint_path=str(tmp_path / "ckpt.db"),
        sweep_interval=0,
    )
    with TestClient(app) as client:
        store = client.app.state.ctx.store
        store.create_user("admin", "t1", hash_password(PASSWORD), "admin")
        store.create_user("viewer", "t1", hash_password(PASSWORD), "viewer")
        store.create_user("auditor", "t1", hash_password(PASSWORD), "auditor")
        store.create_user("other", "t2", hash_password(PASSWORD), "admin")
        yield client


def login(client: TestClient, username: str) -> dict:
    response = client.post(
        "/api/auth/login", json={"username": username, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}


def test_login_rejects_wrong_password(app_client):
    response = app_client.post(
        "/api/auth/login", json={"username": "admin", "password": "bad"}
    )
    assert response.status_code == 401


def test_api_requires_token(app_client):
    assert app_client.get("/api/cases").status_code == 401


def test_viewer_cannot_approve(app_client):
    admin = login(app_client, "admin")
    created = app_client.post(
        "/api/cases", json={"case_id": "INC-RBAC-1", "alert": SSH}, headers=admin
    )
    assert created.status_code == 200

    viewer = login(app_client, "viewer")
    response = app_client.post(
        "/api/cases/INC-RBAC-1/approve",
        json={"approver": "viewer"},
        headers=viewer,
    )
    assert response.status_code == 403


def test_auditor_can_verify_but_not_approve(app_client):
    admin = login(app_client, "admin")
    app_client.post(
        "/api/cases", json={"case_id": "INC-RBAC-2", "alert": SSH}, headers=admin
    )

    auditor = login(app_client, "auditor")
    assert app_client.get("/api/audit/verify", headers=auditor).status_code == 200
    response = app_client.post(
        "/api/cases/INC-RBAC-2/approve",
        json={"approver": "auditor"},
        headers=auditor,
    )
    assert response.status_code == 403


def test_tenant_isolation(app_client):
    admin = login(app_client, "admin")
    app_client.post(
        "/api/cases", json={"case_id": "INC-T1-1", "alert": SCAN}, headers=admin
    )

    other = login(app_client, "other")
    assert app_client.get("/api/cases/INC-T1-1", headers=other).status_code == 404
    assert app_client.get("/api/cases", headers=other).json()["cases"] == []
    assert app_client.get("/api/stats", headers=other).json()["cases"] == 0


def test_viewer_cannot_assign_task(app_client):
    viewer = login(app_client, "viewer")
    response = app_client.post(
        "/api/compliance/findings/anything/task",
        json={"owner": "alice", "due_date": "2026-12-31"},
        headers=viewer,
    )
    assert response.status_code == 403


def test_admin_can_create_user(app_client):
    admin = login(app_client, "admin")
    created = app_client.post(
        "/api/users",
        json={"username": "alice", "password": PASSWORD, "role": "analyst"},
        headers=admin,
    )
    assert created.status_code == 200
    assert created.json()["user"]["role"] == "analyst"

    alice = app_client.post(
        "/api/auth/login",
        json={"username": "alice", "password": PASSWORD},
    )
    assert alice.status_code == 200

    forbidden = app_client.get("/api/users", headers=login(app_client, "alice"))
    assert forbidden.status_code == 403
