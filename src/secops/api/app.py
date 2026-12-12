"""审批台 / 合规台 API。

P2：案件查询、待审批、批准/拒绝、审计校验、超时扫描。
P3：合规发现与证据指纹。
P4.1：登录、RBAC、租户隔离。
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ..app import build_app
from ..auth import (
    CurrentUser,
    hash_password,
    issue_token,
    require_roles,
    require_user,
    verify_password,
)
from ..auth.deps import ROLES
from ..models import case_view
from ..runtime.port import RunResult
from ..store import CaseBusy

STATIC_DIR = Path(__file__).parent / "static"


class AlertIn(BaseModel):
    rule: str
    host: str
    src_ip: str | None = None
    severity_hint: str | None = None
    count: int | None = None
    frequency: int | None = None
    description: str | None = None


class CaseIn(BaseModel):
    case_id: str | None = None
    tenant_id: str | None = None
    alert: AlertIn


class DecisionIn(BaseModel):
    # 审批人一律取 token 里的用户名；这个字段仅保留兼容
    approver: str = ""
    note: str = ""


class TimeoutIn(BaseModel):
    reason: str = "审批超时"


class FindingStatusIn(BaseModel):
    status: str
    actor: str = ""
    note: str = ""


class LoginIn(BaseModel):
    username: str
    password: str


class UserIn(BaseModel):
    username: str = Field(pattern=r"^[A-Za-z0-9_.-]{2,32}$")
    password: str = Field(min_length=8, max_length=128)
    role: str = "viewer"


class UserPatch(BaseModel):
    role: str | None = None
    active: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)


class TaskIn(BaseModel):
    owner: str = Field(min_length=1, max_length=64)
    due_date: str
    note: str = ""


class TaskPatch(BaseModel):
    status: str | None = None
    owner: str | None = Field(default=None, min_length=1, max_length=64)
    due_date: str | None = None
    note: str | None = None


FINDING_STATUSES = {"open", "acknowledged", "risk_accepted", "fixed"}
TASK_STATUSES = {"open", "in_progress", "done", "verified"}


def _valid_date(value: str) -> bool:
    try:
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


def _public_user(user: dict[str, Any]) -> dict[str, Any]:
    return {
        "username": user["username"],
        "tenant_id": user["tenant_id"],
        "role": user["role"],
        "active": bool(user["active"]),
        "created_at": user["created_at"],
    }


def _job_view(job: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in job.items() if key != "alert"}


TERMINAL_EVENTS = {"completed", "interrupted", "cancelled", "error", "budget_exceeded"}


def _spawn_run(ctx: "ApiContext", case_id: str, tenant_id: str, alert: dict[str, Any]) -> None:
    def worker() -> None:
        try:
            for event in ctx.service.open_case_stream(case_id, tenant_id, alert):
                ctx.store.publish_run_event(case_id, event)
        except Exception as exc:  # noqa: BLE001 - 事件流里报错
            ctx.store.publish_run_event(
                case_id, {"type": "error", "error": str(exc)}
            )

    threading.Thread(target=worker, name=f"run-{case_id}", daemon=True).start()


@dataclass
class ApiContext:
    core: Any
    timeout_seconds: int = 900
    sweep_interval: int = 60
    lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def service(self):
        return self.core.service

    @property
    def store(self):
        return self.core.store


def _run_result(result: RunResult) -> dict[str, Any]:
    return {
        "case_id": result.thread_id,
        "run_status": result.status,
        "next": result.next_nodes,
        "pending_approval": result.pending_approval,
        "case_status": result.values.get("status"),
        "classification": result.values.get("classification"),
        "plan": result.values.get("plan"),
        "action_result": result.values.get("action_result"),
    }


def _sweep_once(ctx: ApiContext) -> list[str]:
    with ctx.lock:
        return ctx.service.sweep_timeouts(ctx.timeout_seconds)


async def _sweeper(ctx: ApiContext) -> None:
    while True:
        await asyncio.sleep(ctx.sweep_interval)
        try:
            await asyncio.to_thread(_sweep_once, ctx)
        except Exception:  # noqa: BLE001 - 后台任务不能把进程带崩
            continue


def create_app(
    store_path: str | None = None,
    checkpoint_path: str | None = None,
    timeout_seconds: int | None = None,
    sweep_interval: int | None = None,
    classifier=None,
) -> FastAPI:
    database = (
        store_path
        or os.environ.get("SECOPS_DATABASE_URL")
        or os.environ.get("SECOPS_STORE", "data/api-store.db")
    )
    checkpoint_path = checkpoint_path or os.environ.get(
        "SECOPS_CHECKPOINT", "data/api-checkpoints.db"
    )
    timeout_seconds = int(
        timeout_seconds
        if timeout_seconds is not None
        else os.environ.get("SECOPS_APPROVAL_TIMEOUT", "900")
    )
    sweep_interval = int(
        sweep_interval
        if sweep_interval is not None
        else os.environ.get("SECOPS_SWEEP_INTERVAL", "60")
    )

    core = build_app(database, checkpoint_path, classifier=classifier)
    core.store.seed_controls()
    core.store.backfill_finding_controls()
    ctx = ApiContext(
        core=core, timeout_seconds=timeout_seconds, sweep_interval=sweep_interval
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        task = asyncio.create_task(_sweeper(ctx)) if sweep_interval > 0 else None
        try:
            yield
        finally:
            if task is not None:
                task.cancel()
            core.close()

    app = FastAPI(title="SecOps 审批台", version="0.4.0", lifespan=lifespan)
    app.state.ctx = ctx
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    def _case_for(case_id: str, user: CurrentUser) -> dict[str, Any]:
        case = ctx.store.get_case(case_id, tenant_id=user.tenant_id)
        if case is None:
            raise HTTPException(status_code=404, detail="case not found")
        return case

    # -- 页面 -------------------------------------------------------------
    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/login", include_in_schema=False)
    def login_page() -> FileResponse:
        return FileResponse(STATIC_DIR / "login.html")

    @app.get("/compliance", include_in_schema=False)
    def compliance_page() -> FileResponse:
        return FileResponse(STATIC_DIR / "compliance.html")

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok"}

    # -- 认证 -------------------------------------------------------------
    @app.post("/api/auth/login")
    def login(body: LoginIn) -> dict[str, Any]:
        user = ctx.store.get_user(body.username)
        if (
            user is None
            or not user["active"]
            or not verify_password(body.password, user["password_hash"])
        ):
            raise HTTPException(status_code=401, detail="用户名或密码错误")
        token = issue_token(user["username"], user["tenant_id"], user["role"])
        return {"token": token, "user": _public_user(user)}

    @app.get("/api/auth/me")
    def me(user: CurrentUser = Depends(require_user)) -> dict[str, Any]:
        return {
            "username": user.username,
            "tenant_id": user.tenant_id,
            "role": user.role,
        }

    # -- 用户管理（admin）--------------------------------------------------
    @app.get("/api/users")
    def list_users(
        user: CurrentUser = Depends(require_roles("admin")),
    ) -> dict[str, Any]:
        return {
            "users": [
                _public_user(item) for item in ctx.store.list_users(user.tenant_id)
            ]
        }

    @app.post("/api/users")
    def create_user(
        body: UserIn, user: CurrentUser = Depends(require_roles("admin"))
    ) -> dict[str, Any]:
        if body.role not in ROLES:
            raise HTTPException(status_code=400, detail=f"未知角色: {body.role}")
        if ctx.store.get_user(body.username) is not None:
            raise HTTPException(status_code=409, detail="用户已存在")
        created = ctx.store.create_user(
            body.username,
            user.tenant_id,
            hash_password(body.password),
            body.role,
        )
        return {"user": _public_user(created)}

    @app.patch("/api/users/{username}")
    def update_user(
        username: str,
        body: UserPatch,
        user: CurrentUser = Depends(require_roles("admin")),
    ) -> dict[str, Any]:
        target = ctx.store.get_user(username)
        if target is None or target["tenant_id"] != user.tenant_id:
            raise HTTPException(status_code=404, detail="用户不存在")
        if body.role is not None and body.role not in ROLES:
            raise HTTPException(status_code=400, detail=f"未知角色: {body.role}")
        if username == user.username and body.active is False:
            raise HTTPException(status_code=400, detail="不能禁用自己")
        updated = ctx.store.update_user(
            username,
            role=body.role,
            active=body.active,
            password_hash=hash_password(body.password) if body.password else None,
        )
        return {"user": _public_user(updated)}

    @app.get("/api/stats")
    def stats(user: CurrentUser = Depends(require_user)) -> dict[str, Any]:
        summary = ctx.store.compliance_summary(user.tenant_id)
        return {
            "cases": ctx.store.count_cases(tenant_id=user.tenant_id),
            "pending": ctx.store.count_cases(
                "awaiting_approval", tenant_id=user.tenant_id
            ),
            "actions": ctx.store.count_actions(user.tenant_id),
            "findings": summary["total"],
        }

    # -- 案件 -------------------------------------------------------------
    @app.post("/api/cases")
    def create_case(
        body: CaseIn, user: CurrentUser = Depends(require_roles("admin", "analyst"))
    ) -> dict[str, Any]:
        case_id = body.case_id or f"INC-{uuid.uuid4().hex[:8].upper()}"
        alert = body.alert.model_dump(exclude_none=True)
        try:
            with ctx.lock:
                result = ctx.service.open_case(case_id, user.tenant_id, alert)
        except CaseBusy as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except Exception as exc:  # noqa: BLE001 - 图内校验失败统一 400
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return _run_result(result)

    @app.post("/api/cases/enqueue")
    def enqueue_case(
        body: CaseIn, user: CurrentUser = Depends(require_roles("admin", "analyst"))
    ) -> dict[str, Any]:
        case_id = body.case_id or f"INC-{uuid.uuid4().hex[:8].upper()}"
        alert = body.alert.model_dump(exclude_none=True)
        try:
            job = ctx.store.enqueue_case(case_id, user.tenant_id, alert)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"job": _job_view(job)}

    @app.get("/api/queue")
    def list_queue(
        status: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
        user: CurrentUser = Depends(require_user),
    ) -> dict[str, Any]:
        jobs = ctx.store.list_queue(
            tenant_id=user.tenant_id, status=status, limit=limit
        )
        return {"jobs": [_job_view(job) for job in jobs]}

    @app.post("/api/cases/stream")
    def create_case_stream(
        body: CaseIn, user: CurrentUser = Depends(require_roles("admin", "analyst"))
    ):
        """SSE：边跑边推节点事件。"""
        case_id = body.case_id or f"INC-{uuid.uuid4().hex[:8].upper()}"
        alert = body.alert.model_dump(exclude_none=True)

        def events():
            try:
                for event in ctx.service.open_case_stream(
                    case_id, user.tenant_id, alert
                ):
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
            except Exception as exc:  # noqa: BLE001
                payload = {"type": "error", "error": str(exc)}
                yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/api/cases/run", status_code=202)
    def run_case_async(
        body: CaseIn, user: CurrentUser = Depends(require_roles("admin", "analyst"))
    ) -> dict[str, Any]:
        case_id = body.case_id or f"INC-{uuid.uuid4().hex[:8].upper()}"
        if ctx.store.get_case(case_id, user.tenant_id) is not None:
            raise HTTPException(status_code=409, detail=f"case {case_id} 已存在")
        alert = body.alert.model_dump(exclude_none=True)
        _spawn_run(ctx, case_id, user.tenant_id, alert)
        return {"case_id": case_id, "status": "started"}

    @app.get("/api/cases/{case_id}/events")
    def case_events(
        case_id: str,
        last_event_id: int = Query(default=0, ge=0),
        last_event_header: str | None = Header(default=None, alias="Last-Event-ID"),
        user: CurrentUser = Depends(require_user),
    ):
        existing = ctx.store.get_case(case_id)
        if existing is not None and existing["tenant_id"] != user.tenant_id:
            raise HTTPException(status_code=404, detail="case not found")
        last = last_event_id
        if last_event_header:
            try:
                last = max(last, int(last_event_header))
            except ValueError:
                pass

        def events():
            cursor = last
            idle = 0
            # 后台线程可能还没 upsert 案件，先等它出现
            for _ in range(50):
                if ctx.store.get_case(case_id) is not None:
                    break
                time.sleep(0.1)
            current = ctx.store.get_case(case_id)
            if current is None or current["tenant_id"] != user.tenant_id:
                return
            while True:
                pending = ctx.store.list_run_events(case_id, after_id=cursor)
                if pending:
                    idle = 0
                    for item in pending:
                        cursor = item["id"]
                        yield f"id: {item['id']}\n"
                        yield (
                            "data: "
                            + json.dumps(item["event"], ensure_ascii=False)
                            + "\n\n"
                        )
                        if item["event"].get("type") in TERMINAL_EVENTS:
                            return
                    continue

                current_case = ctx.store.get_case(case_id, user.tenant_id)
                run = ctx.store.get_run(case_id, user.tenant_id)
                finished = (
                    current_case is not None
                    and current_case["status"]
                    in ("closed", "rejected", "timeout", "cancelled")
                    and (run is None or run["status"] != "running")
                )
                if finished and idle >= 1:
                    return
                idle += 1
                if idle > 100:
                    return
                time.sleep(0.2)

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/api/cases/{case_id}/cancel")
    def cancel_case(
        case_id: str,
        user: CurrentUser = Depends(require_roles("admin", "analyst")),
    ) -> dict[str, Any]:
        _case_for(case_id, user)
        if not ctx.core.cancels.request(case_id):
            raise HTTPException(status_code=409, detail="没有正在运行的任务可取消")
        return {"cancelled": True, "case_id": case_id}

    @app.get("/api/cases")
    def list_cases(
        status: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
        user: CurrentUser = Depends(require_user),
    ) -> dict[str, Any]:
        rows = ctx.store.list_cases(
            status=status, limit=limit, tenant_id=user.tenant_id
        )
        return {"cases": [case_view(row) for row in rows]}

    @app.get("/api/cases/{case_id}")
    def get_case(
        case_id: str, user: CurrentUser = Depends(require_user)
    ) -> dict[str, Any]:
        case = _case_for(case_id, user)
        snapshot = ctx.service.snapshot(case_id)
        return {
            "case": case_view(case),
            "snapshot": {
                "run_status": snapshot.status,
                "next": snapshot.next_nodes,
                "pending_approval": snapshot.pending_approval,
                "classification": snapshot.values.get("classification"),
                "plan": snapshot.values.get("plan"),
                "approval": snapshot.values.get("approval"),
                "action_result": snapshot.values.get("action_result"),
            },
        }

    @app.get("/api/approvals")
    def list_approvals(
        limit: int = Query(default=100, ge=1, le=500),
        user: CurrentUser = Depends(require_user),
    ) -> dict[str, Any]:
        rows = ctx.store.list_cases(
            status="awaiting_approval", limit=limit, tenant_id=user.tenant_id
        )
        approvals = []
        for row in rows:
            snapshot = ctx.service.snapshot(row["case_id"])
            if snapshot.status != "interrupted":
                continue
            approvals.append(
                {
                    "case": case_view(row),
                    "pending_approval": snapshot.pending_approval,
                }
            )
        return {"approvals": approvals}

    def _decide(
        case_id: str,
        approved: bool | None,
        body: DecisionIn,
        user: CurrentUser,
    ) -> dict[str, Any]:
        case = _case_for(case_id, user)
        if case["status"] != "awaiting_approval":
            raise HTTPException(
                status_code=409,
                detail=f"case 状态是 {case['status']}，不在等待审批",
            )
        with ctx.lock:
            try:
                result = ctx.service.decide(
                    case_id, approved, approver=user.username, note=body.note
                )
            except CaseBusy as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
        return _run_result(result)

    @app.post("/api/cases/{case_id}/approve")
    def approve(
        case_id: str,
        body: DecisionIn,
        user: CurrentUser = Depends(require_roles("admin", "analyst")),
    ) -> dict[str, Any]:
        return _decide(case_id, True, body, user)

    @app.post("/api/cases/{case_id}/reject")
    def reject(
        case_id: str,
        body: DecisionIn,
        user: CurrentUser = Depends(require_roles("admin", "analyst")),
    ) -> dict[str, Any]:
        return _decide(case_id, False, body, user)

    @app.post("/api/cases/{case_id}/timeout")
    def timeout(
        case_id: str,
        body: TimeoutIn,
        user: CurrentUser = Depends(require_roles("admin", "analyst")),
    ) -> dict[str, Any]:
        return _decide(
            case_id, None, DecisionIn(approver="system", note=body.reason), user
        )

    # -- 审计 -------------------------------------------------------------
    @app.get("/api/audit/verify")
    def audit_verify(
        user: CurrentUser = Depends(require_roles("admin", "auditor")),
    ) -> dict[str, Any]:
        ok, error = ctx.service.verify_audit()
        case_ids = {
            row["case_id"]
            for row in ctx.store.list_cases(limit=10000, tenant_id=user.tenant_id)
        }
        finding_keys = {
            row["finding_key"]
            for row in ctx.store.list_findings(limit=10000, tenant_id=user.tenant_id)
        }

        def visible(event: dict[str, Any]) -> bool:
            cid = event["case_id"]
            if cid in case_ids:
                return True
            if cid.startswith("compliance:"):
                return cid.split(":", 1)[1] in finding_keys
            return False

        events = [event for event in ctx.service.audit_events() if visible(event)]
        return {
            "ok": ok,
            "error": error,
            "count": len(events),
            "events": events[-100:],
        }

    # -- 合规 -------------------------------------------------------------
    @app.get("/api/compliance/findings")
    def list_findings(
        status: str | None = Query(default=None),
        framework: str | None = Query(default=None),
        limit: int = Query(default=200, ge=1, le=1000),
        user: CurrentUser = Depends(require_user),
    ) -> dict[str, Any]:
        rows = ctx.store.list_findings(
            status=status, limit=1000, tenant_id=user.tenant_id
        )
        if framework:
            rows = [row for row in rows if row["compliance"].get(framework)]
        return {"findings": rows[:limit], "count": len(rows)}

    @app.get("/api/compliance/summary")
    def compliance_summary(
        user: CurrentUser = Depends(require_user),
    ) -> dict[str, Any]:
        return ctx.store.compliance_summary(user.tenant_id)

    @app.post("/api/compliance/findings/{finding_key}/status")
    def set_finding_status(
        finding_key: str,
        body: FindingStatusIn,
        user: CurrentUser = Depends(require_roles("admin", "analyst")),
    ) -> dict[str, Any]:
        if body.status not in FINDING_STATUSES:
            raise HTTPException(
                status_code=400, detail=f"未知状态: {body.status}"
            )
        before = ctx.store.get_finding(finding_key, tenant_id=user.tenant_id)
        if before is None:
            raise HTTPException(status_code=404, detail="finding not found")

        updated = ctx.store.set_finding_status(finding_key, body.status)
        ctx.core.auditor.append(
            f"compliance:{finding_key}",
            "compliance_status_changed",
            {
                "finding_key": finding_key,
                "host": before["host"],
                "check_id": before["check_id"],
                "from": before["status"],
                "to": body.status,
                "actor": user.username,
                "note": body.note,
            },
        )
        return {"finding": updated}

    # -- 控制项与整改任务 -------------------------------------------------
    @app.get("/api/compliance/controls")
    def compliance_controls(
        user: CurrentUser = Depends(require_user),
    ) -> dict[str, Any]:
        summary = ctx.store.control_summary(user.tenant_id)
        return {
            "controls": summary["controls"],
            "unmapped": summary["unmapped"],
        }

    @app.get("/api/compliance/tasks")
    def list_tasks(
        status: str | None = Query(default=None),
        user: CurrentUser = Depends(require_user),
    ) -> dict[str, Any]:
        tasks = ctx.store.list_tasks(tenant_id=user.tenant_id, status=status)
        return {"tasks": tasks, "summary": ctx.store.task_summary(user.tenant_id)}

    @app.post("/api/compliance/findings/{finding_key}/task")
    def create_task(
        finding_key: str,
        body: TaskIn,
        user: CurrentUser = Depends(require_roles("admin", "analyst")),
    ) -> dict[str, Any]:
        if not _valid_date(body.due_date):
            raise HTTPException(status_code=400, detail="截止日期格式应为 YYYY-MM-DD")
        finding = ctx.store.get_finding(finding_key, tenant_id=user.tenant_id)
        if finding is None:
            raise HTTPException(status_code=404, detail="finding not found")

        task = ctx.store.create_task(
            finding_key,
            user.tenant_id,
            body.owner,
            body.due_date,
            body.note,
        )
        ctx.core.auditor.append(
            f"compliance:{finding_key}",
            "compliance_task_assigned",
            {
                "task_id": task["task_id"],
                "finding_key": finding_key,
                "check_id": finding["check_id"],
                "host": finding["host"],
                "owner": body.owner,
                "due_date": body.due_date,
                "actor": user.username,
            },
        )
        return {"task": task}

    @app.patch("/api/compliance/tasks/{task_id}")
    def update_task(
        task_id: str,
        body: TaskPatch,
        user: CurrentUser = Depends(require_roles("admin", "analyst")),
    ) -> dict[str, Any]:
        before = ctx.store.get_task(task_id, user.tenant_id)
        if before is None:
            raise HTTPException(status_code=404, detail="task not found")
        if body.status is not None and body.status not in TASK_STATUSES:
            raise HTTPException(status_code=400, detail=f"未知任务状态: {body.status}")
        if body.due_date is not None and not _valid_date(body.due_date):
            raise HTTPException(status_code=400, detail="截止日期格式应为 YYYY-MM-DD")

        task = ctx.store.update_task(
            task_id,
            user.tenant_id,
            status=body.status,
            owner=body.owner,
            due_date=body.due_date,
            note=body.note,
        )
        ctx.core.auditor.append(
            f"compliance:{before['finding_key']}",
            "compliance_task_updated",
            {
                "task_id": task_id,
                "finding_key": before["finding_key"],
                "from": before["status"],
                "to": (task or {}).get("status"),
                "actor": user.username,
            },
        )
        return {"task": task}

    @app.get("/api/compliance/posture")
    def compliance_posture(
        user: CurrentUser = Depends(require_user),
    ) -> dict[str, Any]:
        controls = ctx.store.control_summary(user.tenant_id)
        return {
            "controls": controls["controls"],
            "unmapped": controls["unmapped"],
            "tasks": ctx.store.task_summary(user.tenant_id),
            "findings": ctx.store.compliance_summary(user.tenant_id),
        }

    # -- 运行轨迹 ---------------------------------------------------------
    @app.get("/runs", include_in_schema=False)
    def runs_page() -> FileResponse:
        return FileResponse(STATIC_DIR / "runs.html")

    @app.get("/api/runs")
    def list_runs(
        limit: int = Query(default=100, ge=1, le=500),
        user: CurrentUser = Depends(require_user),
    ) -> dict[str, Any]:
        return {
            "runs": ctx.store.list_runs(tenant_id=user.tenant_id, limit=limit)
        }

    @app.get("/api/runs/{run_id}")
    def get_run(
        run_id: str, user: CurrentUser = Depends(require_user)
    ) -> dict[str, Any]:
        run = ctx.store.get_run(run_id, tenant_id=user.tenant_id)
        if run is None:
            raise HTTPException(status_code=404, detail="run not found")
        return {"run": run, "steps": ctx.store.get_run_steps(run_id)}

    @app.get("/api/usage")
    def usage(user: CurrentUser = Depends(require_user)) -> dict[str, Any]:
        runs = ctx.store.list_runs(tenant_id=user.tenant_id, limit=1000)
        return {
            "runs": len(runs),
            "prompt_tokens": sum(int(run.get("prompt_tokens") or 0) for run in runs),
            "completion_tokens": sum(
                int(run.get("completion_tokens") or 0) for run in runs
            ),
            "total_tokens": sum(int(run.get("total_tokens") or 0) for run in runs),
            "cost_usd": round(
                sum(float(run.get("cost_usd") or 0) for run in runs), 6
            ),
            "budget": int(os.environ.get("SECOPS_TOKEN_BUDGET", "0") or 0),
        }

    return app
