"""案件队列与 worker 测试。"""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from secops.platform.api.app import create_app
from secops.app import build_app
from secops.platform.auth.passwords import hash_password
from secops.platform.worker import process_once

LOW = {
    "rule": "port_scan_internal",
    "host": "pc-07",
    "src_ip": "10.0.0.8",
    "severity_hint": "low",
}
PASSWORD = "Passw0rd!"


def test_queue_claim_and_finish(tmp_path):
    app = build_app(str(tmp_path / "store.db"), str(tmp_path / "ckpt.db"))
    store = app.store
    try:
        job = store.enqueue_case("Q-1", "t1", LOW)
        assert job["status"] == "queued"

        claimed = store.claim_case_job("worker-a")
        assert claimed is not None
        assert claimed["job_id"] == job["job_id"]
        assert claimed["status"] == "running"
        assert store.claim_case_job("worker-b") is None

        store.finish_case_job(job["job_id"], "done")
        assert store.get_job(job["job_id"])["status"] == "done"
    finally:
        app.close()


def test_worker_processes_queued_case(tmp_path):
    app = build_app(str(tmp_path / "store.db"), str(tmp_path / "ckpt.db"))
    try:
        job = app.store.enqueue_case("Q-WORKER-1", "t1", LOW)
        result = process_once(app, "worker-test")
        assert result is not None
        assert result["status"] == "done"
        assert app.store.get_case("Q-WORKER-1")["status"] == "closed"
        assert app.store.get_job(job["job_id"])["status"] == "done"
    finally:
        app.close()


def test_api_enqueue_and_queue_view(tmp_path):
    app = create_app(
        store_path=str(tmp_path / "store.db"),
        checkpoint_path=str(tmp_path / "ckpt.db"),
        sweep_interval=0,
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
            "/api/cases/enqueue",
            json={"case_id": "Q-API-1", "alert": LOW},
            headers=headers,
        )
        assert created.status_code == 200
        job = created.json()["job"]
        assert job["status"] == "queued"
        assert "alert" not in job

        queue = client.get("/api/queue", headers=headers).json()["jobs"]
        assert len(queue) == 1
        assert queue[0]["case_id"] == "Q-API-1"

        duplicate = client.post(
            "/api/cases/enqueue",
            json={"case_id": "Q-API-1", "alert": LOW},
            headers=headers,
        )
        assert duplicate.status_code == 200
        assert duplicate.json()["job"]["job_id"] == job["job_id"]
