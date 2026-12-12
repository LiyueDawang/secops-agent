r"""Postgres 集成测试。

不设 SECOPS_TEST_POSTGRES 时自动跳过；本地起库：
    .\scripts\start-postgres.ps1
    $env:SECOPS_TEST_POSTGRES = "postgresql+psycopg2://secops:secops@127.0.0.1:55432/secops"
    .\.venv\Scripts\python.exe -m pytest tests\test_postgres.py -q
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from secops.app import build_app
from secops.platform.audit import AuditChain
from secops.platform.store import CaseBusy, Store, metadata
from secops.domain.security.compliance import catalog, map_control

URL = os.environ.get("SECOPS_TEST_POSTGRES")
pytestmark = pytest.mark.skipif(
    not URL, reason="未设置 SECOPS_TEST_POSTGRES，跳过 Postgres 集成测试"
)

SSH = {
    "rule": "ssh_bruteforce",
    "host": "web-01",
    "src_ip": "172.19.0.4",
    "severity_hint": "high",
    "frequency": 8,
}


def _clean(store: Store) -> None:
    with store.engine.begin() as conn:
        for table in reversed(metadata.sorted_tables):
            conn.execute(table.delete())
        # checkpointer 表不在业务 metadata 里，测试间也要清
        for table in (
            "checkpoint_writes",
            "checkpoint_blobs",
            "checkpoints",
            "checkpoint_migrations",
        ):
            conn.exec_driver_sql(f"DROP TABLE IF EXISTS {table} CASCADE")


@pytest.fixture()
def store():
    instance = Store(URL, create_schema=True, control_catalog=catalog, control_mapper=map_control)
    _clean(instance)
    yield instance
    instance.close()


def test_crud_and_action_ledger(store):
    store.upsert_case("c1", "t1", {"rule": "x", "host": "h"}, status="new", severity="low")
    case = store.get_case("c1")
    assert case is not None
    assert case["tenant_id"] == "t1"
    assert case["alert"]["rule"] == "x"

    store.set_status("c1", "awaiting_approval")
    assert store.count_cases("awaiting_approval") == 1
    assert store.list_cases(status="awaiting_approval")[0]["case_id"] == "c1"

    action = {"action_id": "a1", "kind": "block_ip", "target": "1.2.3.4"}
    assert store.reserve_action("c1:a1", "c1", action) is True
    assert store.reserve_action("c1:a1", "c1", action) is False

    store.finish_action("c1:a1", {"executed": True})
    assert store.action_count("c1") == 1
    assert store.action_entries("c1")[0]["result"]["executed"] is True


def test_audit_chain_on_postgres(store):
    auditor = AuditChain(store)
    auditor.append("c1", "case_closed", {"outcome": "closed"}, idem_key="finalize:c1")
    auditor.append(
        "c1", "action_executed", {"action": "block_ip"}, idem_key="audit:c1:a1"
    )

    ok, error = auditor.verify()
    assert ok, error

    store.tamper_payload(1, '{"outcome":"tampered"}')
    ok, error = auditor.verify()
    assert not ok
    assert "篡改" in (error or "")


def test_triage_flow_on_postgres(tmp_path):
    clean = Store(URL, create_schema=True, control_catalog=catalog, control_mapper=map_control)
    _clean(clean)
    clean.close()

    app = build_app(URL, str(tmp_path / "ckpt.db"))
    try:
        interrupted = app.service.open_case("INC-PG-1", "t1", SSH)
        assert interrupted.status == "interrupted"
        assert app.store.get_case("INC-PG-1")["status"] == "awaiting_approval"

        resumed = app.service.decide("INC-PG-1", True, approver="alice")
        assert resumed.values["status"] == "contained"
        assert app.store.action_count("INC-PG-1") == 1

        ok, error = app.auditor.verify()
        assert ok, error
    finally:
        app.close()


def test_api_on_postgres(tmp_path):
    from fastapi.testclient import TestClient

    from secops.platform.api.app import create_app

    clean = Store(URL, create_schema=True, control_catalog=catalog, control_mapper=map_control)
    _clean(clean)
    clean.close()

    app = create_app(
        store_path=URL,
        checkpoint_path=str(tmp_path / "ckpt.db"),
        sweep_interval=0,
    )
    with TestClient(app) as client:
        from secops.platform.auth.passwords import hash_password

        store = client.app.state.ctx.store
        store.create_user("pgadmin", "t1", hash_password("Passw0rd!"), "admin")
        token = client.post(
            "/api/auth/login",
            json={"username": "pgadmin", "password": "Passw0rd!"},
        ).json()["token"]
        client.headers.update({"Authorization": f"Bearer {token}"})

        created = client.post(
            "/api/cases", json={"case_id": "INC-PG-API", "alert": SSH}
        ).json()
        assert created["run_status"] == "interrupted"

        approved = client.post(
            "/api/cases/INC-PG-API/approve",
            json={"approver": "alice", "note": "pg"},
        ).json()
        assert approved["case_status"] == "contained"

        audit = client.get("/api/audit/verify").json()
        assert audit["ok"] is True


def test_findings_on_postgres():
    store = Store(URL, create_schema=True, control_catalog=catalog, control_mapper=map_control)
    _clean(store)
    try:
        store.seed_controls()
        alert = {
            "rule": "compliance_finding",
            "host": "web-01",
            "severity_hint": "medium",
            "sca": {
                "policy": "CIS Benchmark",
                "check_id": "31029",
                "title": "Ensure gpgcheck is globally activated",
                "result": "failed",
                "compliance": {"cis": "1.2.2"},
                "remediation": "set gpgcheck=1",
            },
        }
        key = store.upsert_finding_from_alert(alert, "t1")
        finding = store.get_finding(key)
        assert finding is not None
        assert finding["result"] == "failed"
        assert finding["control_id"] == "8.1.4.4"

        summary = store.compliance_summary()
        assert summary["total"] == 1
        assert summary["frameworks"]["cis"]["failed"] == 1
        assert len(summary["evidence_digest"]) == 64

        task = store.create_task(key, "t1", "alice", "2026-12-31")
        assert task["status"] == "open"
        assert store.task_summary("t1")["total"] == 1
    finally:
        _clean(store)
        store.close()


def test_checkpoint_survives_app_restart(tmp_path):
    clean = Store(URL, create_schema=True, control_catalog=catalog, control_mapper=map_control)
    _clean(clean)
    clean.close()

    checkpoint = str(tmp_path / "ckpt.db")
    first = build_app(URL, checkpoint)
    try:
        first.service.open_case("INC-PG-RESUME", "t1", SSH)
    finally:
        first.close()

    second = build_app(URL, checkpoint)
    try:
        snapshot = second.service.snapshot("INC-PG-RESUME")
        assert snapshot.status == "interrupted"
        resumed = second.service.decide("INC-PG-RESUME", True, approver="alice")
        assert resumed.values["status"] == "contained"
    finally:
        second.close()


def test_case_lock_is_cross_connection():
    first = Store(URL, create_schema=True, control_catalog=catalog, control_mapper=map_control)
    second = Store(URL, create_schema=True, control_catalog=catalog, control_mapper=map_control)
    try:
        with first.case_lock("lock-case"):
            with pytest.raises(CaseBusy):
                with second.case_lock("lock-case"):
                    pass
        with second.case_lock("lock-case"):
            pass
    finally:
        first.close()
        second.close()


def test_queue_on_postgres(store):
    job = store.enqueue_case("PG-Q-1", "t1", SSH)
    claimed = store.claim_case_job("worker-pg")
    assert claimed is not None
    assert claimed["job_id"] == job["job_id"]
    store.finish_case_job(job["job_id"], "done")
    assert store.get_job(job["job_id"])["status"] == "done"


def test_alembic_migration_creates_schema():
    engine = create_engine(URL)
    metadata.drop_all(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP TABLE IF EXISTS alembic_version")
    engine.dispose()

    root = Path(__file__).resolve().parents[1]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", URL)
    command.upgrade(config, "head")

    engine = create_engine(URL)
    tables = set(inspect(engine).get_table_names())
    engine.dispose()
    assert {
        "cases",
        "action_ledger",
        "audit_events",
        "findings",
        "users",
        "controls",
        "remediation_tasks",
        "runs",
        "run_steps",
        "case_queue",
    } <= tables
    assert "alembic_version" in tables

