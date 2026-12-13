"""审批台 / 合规台 HTTP API（FastAPI 应用工厂）。

这个模块是"人机边界"：Agent 在图里决定要不要执行，人在这里批/拒/超时。

四块路由，按业务分组：
- 认证与用户：登录发 token、RBAC 用户管理（P4.1）；
- 案件与审批：案件查询、待审批列表、批准/拒绝/置超时、审计校验；
- 队列与流式：入队（worker 消费）、后台运行 + SSE 事件回放（Last-Event-ID 重连）；
- 合规与轨迹：SCA 发现、控制项覆盖、整改任务、运行轨迹与账本用量。

三个刻意的实现选择：
1. **应用工厂 + 闭包路由**：create_app() 里装配 core（图/存储/工具），路由以闭包
   直接捕获 ctx，避免全局单例，测试可每次建独立 app；
2. **审批人/操作人一律来自 token**，不信请求体（DecisionIn.approver 只是兼容字段）；
3. **后台运行在独立线程**（_spawn_run），事件落 run_events 表；SSE 端点只读表，
   进程内不维护广播缓存——断线重连、多客户端都靠表 + Last-Event-ID。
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

from secops.app import build_app
from secops.platform.auth import (
    CurrentUser,
    hash_password,
    issue_token,
    require_roles,
    require_user,
    verify_password,
)
from secops.platform.auth.deps import ROLES
from secops.platform.models import case_view
from secops.agent.runtime.port import RunResult
from secops.platform.store import CaseBusy

STATIC_DIR = Path(__file__).parent / "static"


# ---- 请求模型：只放外部契约字段 ----
class AlertIn(BaseModel):
    """接入一条告警的最小字段；其余字段由 normalize 节点补默认值。"""

    rule: str
    host: str
    src_ip: str | None = None  # FIM/合规类告警没有源 IP
    severity_hint: str | None = None
    count: int | None = None
    frequency: int | None = None  # 聚合次数，用于暴破阈值判断
    description: str | None = None


class CaseIn(BaseModel):
    """建案请求；case_id 不传时由服务端生成，tenant 以 token 为准。"""

    case_id: str | None = None
    tenant_id: str | None = None
    alert: AlertIn


class DecisionIn(BaseModel):
    """审批结论；approver 仅保留兼容，真实审批人取 token 里的用户名。"""

    approver: str = ""
    note: str = ""


class TimeoutIn(BaseModel):
    """人工把审批置超时（sweep 之外的手动路径）。"""

    reason: str = "审批超时"


class FindingStatusIn(BaseModel):
    """合规发现状态流转（open/acknowledged/risk_accepted/fixed）。"""

    status: str
    actor: str = ""
    note: str = ""


class LoginIn(BaseModel):
    """登录请求；密码只在这里出现，不落日志。"""

    username: str
    password: str


class UserIn(BaseModel):
    """建用户；用户名白名单字符、密码长度在 schema 层先挡一道。"""

    username: str = Field(pattern=r"^[A-Za-z0-9_.-]{2,32}$")
    password: str = Field(min_length=8, max_length=128)
    role: str = "viewer"


class UserPatch(BaseModel):
    """改角色/启停/重置密码；字段全可选，未传的不动。"""

    role: str | None = None
    active: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)


class TaskIn(BaseModel):
    """派整改任务：负责人 + 截止日期（ISO 日期，服务端再校验）。"""

    owner: str = Field(min_length=1, max_length=64)
    due_date: str
    note: str = ""


class TaskPatch(BaseModel):
    """整改任务状态/负责人/截止日期更新。"""

    status: str | None = None
    owner: str | None = Field(default=None, min_length=1, max_length=64)
    due_date: str | None = None
    note: str | None = None


class EvalIn(BaseModel):
    """工作台触发评测：agent / heldout_v2 / heldout_v3 / retrieval / retrieval_rrf / rag / sft。"""

    name: str = Field(pattern=r"^(agent|heldout_v2|heldout_v3|retrieval|retrieval_rrf|rag|sft)$")


# 状态白名单：路由层先拒绝非法值，避免写库后才发现
FINDING_STATUSES = {"open", "acknowledged", "risk_accepted", "fixed"}
TASK_STATUSES = {"open", "in_progress", "done", "verified"}


def _valid_date(value: str) -> bool:
    """ISO 日期校验（due_date 用）；解析失败即拒绝，不做宽松猜测。"""
    try:
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


def _public_user(user: dict[str, Any]) -> dict[str, Any]:
    """用户视图：绝不返回 password_hash。"""
    return {
        "username": user["username"],
        "tenant_id": user["tenant_id"],
        "role": user["role"],
        "active": bool(user["active"]),
        "created_at": user["created_at"],
    }


def _job_view(job: dict[str, Any]) -> dict[str, Any]:
    """队列 job 视图：去掉 alert 原文，列表接口不返回大字段。"""
    return {key: value for key, value in job.items() if key != "alert"}


# SSE 的终止事件：到达这些类型后客户端可以关闭连接（completed 是低危关单）
TERMINAL_EVENTS = {"completed", "interrupted", "cancelled", "error", "budget_exceeded"}


def _spawn_run(ctx: "ApiContext", case_id: str, tenant_id: str, alert: dict[str, Any]) -> None:
    """后台线程跑一次分诊，把每个节点事件落 run_events 表。

    为什么用线程而不是 asyncio 任务：图执行是同步代码（SQL/图调用），
    在线程里跑不阻塞事件循环；线程 daemon=True，进程退出不等待。
    为什么事件先落库再给 SSE：客户端断线/多客户端/重连都靠表回放，
    进程内广播会丢事件。
    """

    def worker() -> None:
        try:
            for event in ctx.service.open_case_stream(case_id, tenant_id, alert):
                ctx.store.publish_run_event(case_id, event)
        except Exception as exc:  # noqa: BLE001 - 事件流里报错
            # 异常也要变成一条 error 事件，SSE 客户端才知道运行结束
            ctx.store.publish_run_event(
                case_id, {"type": "error", "error": str(exc)}
            )

    threading.Thread(target=worker, name=f"run-{case_id}", daemon=True).start()


@dataclass
class ApiContext:
    """路由闭包共享的运行时上下文（应用工厂的"装配产物"）。

    core 是 build_app() 的结果（store/service/graph/工具）；
    lock 用于串行化图操作——P 阶段是进程内锁，多 worker 由 store 的
    advisory lock 兜底；sweep_interval=0 表示关闭超时扫描（测试常用）。
    """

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
    """把运行时快照收敛成 API 稳定字段：客户端不依赖 state 内部键名。"""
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
    """扫一轮超时审批；持锁避免和人工审批同时改同一个案件。"""
    with ctx.lock:
        return ctx.service.sweep_timeouts(ctx.timeout_seconds)


async def _sweeper(ctx: ApiContext) -> None:
    """审批超时扫描协程（应用 lifespan 内启动，interval<=0 时不启动）。

    为什么存在：图停在 interrupt 等审批时没有活动请求，不主动扫就会一直挂着。
    为什么 asyncio.sleep + to_thread：sleep 不阻塞事件循环；_sweep_once 是同步
    SQL/图操作，丢线程池避免卡住 FastAPI。
    为什么异常后 continue：后台任务抛一次就永久死掉，宁可留痕也要保证下一轮继续。
    """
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
    """构建 FastAPI 应用（测试与 uvicorn 都走这里，保证同一装配路径）。

    参数缺省时按优先级读环境变量：
    - database: store_path > SECOPS_DATABASE_URL > SECOPS_STORE > data/api-store.db
    - checkpoint: checkpoint_path > SECOPS_CHECKPOINT
    - timeout: timeout_seconds > SECOPS_APPROVAL_TIMEOUT（默认 900s）
    - sweep_interval: sweep_interval > SECOPS_SWEEP_INTERVAL（0 表示关闭扫描）

    装配顺序：build_app（store/审计/工具/图/运行时）→ seed 控制项目录 →
    回填 findings.control_id → 建 ApiContext → lifespan 里起 sweep 协程。
    路由全部是闭包，捕获 ctx；app.state.ctx 暴露给测试取 store/service。
    """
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

    # A2A 核心子集（D7=C）：真实 HTTP，根路径挂载；executor 复用同一 service/store，
    # 不另起执行引擎；tenant 由 X-Tenant-Id 头传入（演示级鉴权，见 ADR-0015）
    from secops.agent.a2a.executor import A2AExecutor
    from secops.agent.a2a.server import build_a2a_router

    executor = A2AExecutor(service=ctx.service, store=ctx.store)
    app.include_router(build_a2a_router(executor))

    def _case_for(case_id: str, user: CurrentUser) -> dict[str, Any]:
        """取本租户案件；不存在或跨租户统一 404（不泄露存在性）。"""
        case = ctx.store.get_case(case_id, tenant_id=user.tenant_id)
        if case is None:
            raise HTTPException(status_code=404, detail="case not found")
        return case

    # -- 页面 -------------------------------------------------------------
    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        """一站式工作台（可视化所有能力）；经典审批台保留在 /classic。"""
        return FileResponse(STATIC_DIR / "workbench.html", headers={"Cache-Control": "no-store"})

    @app.get("/classic", include_in_schema=False)
    def classic_index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-store"})

    @app.get("/login", include_in_schema=False)
    def login_page() -> FileResponse:
        return FileResponse(STATIC_DIR / "login.html", headers={"Cache-Control": "no-store"})

    @app.get("/compliance", include_in_schema=False)
    def compliance_page() -> FileResponse:
        return FileResponse(STATIC_DIR / "compliance.html", headers={"Cache-Control": "no-store"})

    @app.get("/health")
    def health() -> dict[str, Any]:
        """存活探针：不依赖 DB，容器编排用。"""
        return {"status": "ok", "ui": "workbench", "version": "2.3"}

    # -- 认证 -------------------------------------------------------------
    @app.post("/api/auth/login")
    def login(body: LoginIn) -> dict[str, Any]:
        """校验密码并签发 HMAC token（默认 8h）；失败统一 401，不区分用户不存在/密码错。"""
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
        """当前身份：前端按 role 显隐按钮，权限最终仍由 API 强制。"""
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
        """本租户用户列表（仅 admin）；不返回 password_hash。"""
        return {
            "users": [
                _public_user(item) for item in ctx.store.list_users(user.tenant_id)
            ]
        }

    @app.post("/api/users")
    def create_user(
        body: UserIn, user: CurrentUser = Depends(require_roles("admin"))
    ) -> dict[str, Any]:
        """建用户（仅 admin，仅本租户）；角色白名单 + 重名 409。"""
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
        """改角色/启停/重置密码；禁止 admin 禁用自己（防锁死）。"""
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
        """审批台顶部统计：本租户案件/待审批/动作/发现数。"""
        summary = ctx.store.compliance_summary(user.tenant_id)
        return {
            "cases": ctx.store.count_cases(tenant_id=user.tenant_id),
            "pending": ctx.store.count_cases(
                "awaiting_approval", tenant_id=user.tenant_id
            ),
            "actions": ctx.store.count_actions(user.tenant_id),
            "findings": summary["total"],
        }

    # -- 工作台聚合 -------------------------------------------------------
    @app.get("/api/dashboard")
    def dashboard(user: CurrentUser = Depends(require_user)) -> dict[str, Any]:
        """工作台总览：案件/审批/动作/合规 + 审计链 + token/成本 + 最近运行。"""
        runs = ctx.store.list_runs(tenant_id=user.tenant_id, limit=1000)
        audit_ok, audit_error = ctx.core.auditor.verify()
        events = ctx.core.auditor.events()
        return {
            "cases": ctx.store.count_cases(tenant_id=user.tenant_id),
            "pending": ctx.store.count_cases(
                "awaiting_approval", tenant_id=user.tenant_id
            ),
            "actions": ctx.store.count_actions(user.tenant_id),
            "findings": ctx.store.compliance_summary(user.tenant_id)["total"],
            "audit": {
                "ok": audit_ok,
                "error": audit_error,
                "events": len(events),
            },
            "usage": {
                "runs": len(runs),
                "tokens": sum(int(run.get("total_tokens") or 0) for run in runs),
                "cost_usd": round(
                    sum(float(run.get("cost_usd") or 0) for run in runs), 6
                ),
            },
            "recent_runs": runs[:5],
        }

    @app.get("/api/knowledge/search")
    def knowledge_search(
        q: str = Query(min_length=1),
        top_k: int = Query(default=3, ge=1, le=10),
        mode: str | None = Query(default=None),
        user: CurrentUser = Depends(require_user),
    ) -> dict[str, Any]:
        """知识库检索（工作台用）：返回命中与 score_parts，便于画评分条。"""
        kb = ctx.core.knowledge
        if kb is None:
            raise HTTPException(status_code=503, detail="知识库未装配")
        hits = kb.search(q, top_k=top_k, **({"mode": mode} if mode else {}))
        return {"query": q, "mode": mode or "hybrid", "hits": hits}

    @app.post("/api/eval/run")
    def run_eval(
        body: EvalIn,
        user: CurrentUser = Depends(require_roles("admin", "analyst")),
    ) -> dict[str, Any]:
        """工作台一键评测：同步跑小数据集并返回报告（结果是实跑，不是缓存）。"""
        root = Path(__file__).resolve().parents[4]
        name = body.name
        if name in ("agent", "heldout_v2", "heldout_v3"):
            from secops.agent.eval.agent import load_tasks, run_tasks

            files = {
                "agent": "eval/tasks/agent_tasks.jsonl",
                "heldout_v2": "eval/tasks/heldout_v2_tasks.jsonl",
                "heldout_v3": "eval/tasks/heldout_v3_tasks.jsonl",
            }
            return run_tasks(load_tasks(root / files[name]))
        if name in ("retrieval", "retrieval_rrf"):
            from secops.agent.eval.retrieval import evaluate, load_queries
            from secops.agent.rag import load_default

            queries = load_queries(root / "eval/retrieval_tasks.jsonl")
            fusion = "rrf" if name.endswith("rrf") else "linear"
            return evaluate(
                load_default(),
                queries,
                fusion=fusion,
                expand=name.endswith("rrf"),
            )
        if name == "rag":
            from secops.agent.eval.rag import load_tasks
            from secops.agent.eval.rag_metrics import evaluate_rag
            from secops.agent.rag import load_default

            return evaluate_rag(
                load_tasks(root / "eval/rag_eval_tasks.jsonl"),
                load_default().search,
            )
        from secops.agent.eval.sft_data import build_dataset

        return build_dataset(
            root / "eval/tasks/agent_tasks.jsonl",
            root / "data/sft",
            [
                root / "eval/tasks/heldout_tasks.jsonl",
                root / "eval/tasks/heldout_v2_tasks.jsonl",
                root / "eval/tasks/heldout_v3_tasks.jsonl",
                root / "eval/rag_eval_tasks.jsonl",
            ],
        )

    # -- 案件 -------------------------------------------------------------
    @app.post("/api/cases")
    def create_case(
        body: CaseIn, user: CurrentUser = Depends(require_roles("admin", "analyst"))
    ) -> dict[str, Any]:
        """同步建案并跑到中断/终态：低危直接关单，高危返回 interrupted。

        持进程内锁跑图（与 sweep/decide 串行）；异常映射成 409/400，
        客户端不需要理解图内部错误类型。
        """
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
        """只入队，不执行：由 worker 进程消费（多进程/崩溃恢复路径）。

        入队幂等：同一 case_id 重复入队返回原 job；案件已存在则 409。
        """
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
        """队列视图：queued/running/done/error，按创建时间倒序。"""
        jobs = ctx.store.list_queue(
            tenant_id=user.tenant_id, status=status, limit=limit
        )
        return {"jobs": [_job_view(job) for job in jobs]}

    @app.post("/api/cases/stream")
    def create_case_stream(
        body: CaseIn, user: CurrentUser = Depends(require_roles("admin", "analyst"))
    ):
        """SSE：同步跑图，边跑边把节点事件推给当前连接。

        与 /api/cases/run + /events 的区别：这条是**进程内实时流**，
        连接断开就结束、不落库；run/events 才是可重连、多客户端的正式路径。
        事件格式遵循 SSE：每条 `data: <json>` + 空行。
        """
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
            # 关缓存 + 关 nginx 缓冲：SSE 要立即到达客户端，而不是被代理攒批
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.post("/api/cases/run", status_code=202)
    def run_case_async(
        body: CaseIn, user: CurrentUser = Depends(require_roles("admin", "analyst"))
    ) -> dict[str, Any]:
        """异步建案：后台线程跑图，202 立即返回 case_id；客户端再订阅 /events。

        与 /cases 的区别：HTTP 请求不等待图跑完，适合前端"直播"场景；
        运行产物仍落 cases/run_events，进程崩溃会丢正在跑的 run（已知边界）。
        """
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
        """SSE 事件流：先回放历史（id > last），再轮询新事件。

        重连协议：浏览器 EventSource 会自动带 Last-Event-ID 请求头；
        也接受 query 的 last_event_id（curl 调试方便），取两者较大值。
        终止条件：收到 TERMINAL_EVENTS、案件终态且 run 不再 running、
        或空闲轮询超过上限（防止连接永久挂着）。
        租户校验放在流开始前与每次取 case 时，跨租户一律 404/直接结束。
        """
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
            # 后台线程可能还没 upsert 案件（/run 先返回 202）：最多等 5s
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
                # 空闲上限：100 次 × 0.2s ≈ 20s，避免客户端掉线后连接永久挂着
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
        """协作式取消：只置取消标志，节点边界生效；没有活动运行则 409。"""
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
        """本租户案件列表（可按状态过滤），字段走 case_view 稳定契约。"""
        rows = ctx.store.list_cases(
            status=status, limit=limit, tenant_id=user.tenant_id
        )
        return {"cases": [case_view(row) for row in rows]}

    @app.get("/api/cases/{case_id}")
    def get_case(
        case_id: str, user: CurrentUser = Depends(require_user)
    ) -> dict[str, Any]:
        """案件 + 图快照：审批台详情页用，包含 plan/pending_approval。"""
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
        """待审批列表：以"图还停在 interrupt"为准，不信业务状态单独判断。

        cases.status=awaiting_approval 只是索引线索；快照不在 interrupted
        的案件（刚被批准/超时）会跳过，避免审批台显示已失效卡片。
        """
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
        """批准/拒绝/超时的公共路径：校验状态 → 持锁恢复 → 返回快照。

        状态冲突返回 409（并发审批/已被 sweep 处理）；审批人取 token 用户名，
        请求体里的 approver 不参与落库。
        """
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
        """批准：恢复图 → 执行动作 → 结案（审计同时写 action_executed/case_closed）。"""
        return _decide(case_id, True, body, user)

    @app.post("/api/cases/{case_id}/reject")
    def reject(
        case_id: str,
        body: DecisionIn,
        user: CurrentUser = Depends(require_roles("admin", "analyst")),
    ) -> dict[str, Any]:
        """拒绝：不执行动作，案件 rejected。"""
        return _decide(case_id, False, body, user)

    @app.post("/api/cases/{case_id}/timeout")
    def timeout(
        case_id: str,
        body: TimeoutIn,
        user: CurrentUser = Depends(require_roles("admin", "analyst")),
    ) -> dict[str, Any]:
        """手动置超时（sweep 之外的兜底），同样不执行动作。"""
        return _decide(
            case_id, None, DecisionIn(approver="system", note=body.reason), user
        )

    # -- 审计 -------------------------------------------------------------
    @app.get("/api/audit/verify")
    def audit_verify(
        user: CurrentUser = Depends(require_roles("admin", "auditor")),
    ) -> dict[str, Any]:
        """校验整条哈希链，并按租户过滤可见事件。

        链本身是全局的（所有租户一条链），这里用"案件 id 集合 +
        合规 finding 集合"做可见性过滤：事件属于可见案件或
        compliance:{finding_key} 才返回；校验结果仍是全局结论。
        """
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
            # 只回最近 100 条：审批台展示用，完整审计走导出/锚点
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
        """合规发现列表：可按状态/框架过滤；framework 在内存里过滤 compliance JSON。"""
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
        """合规汇总：状态/结果/严重度分布 + 框架覆盖 + 证据指纹。"""
        return ctx.store.compliance_summary(user.tenant_id)

    @app.post("/api/compliance/findings/{finding_key}/status")
    def set_finding_status(
        finding_key: str,
        body: FindingStatusIn,
        user: CurrentUser = Depends(require_roles("admin", "analyst")),
    ) -> dict[str, Any]:
        """发现状态流转：先校验白名单，再写库，最后写审计链（case_id=compliance:{key}）。"""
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
        """控制项覆盖表：每个控制项的发现数/失败数/未关闭数 + 未映射计数。"""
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
        """整改任务列表 + 汇总（含逾期数）。"""
        tasks = ctx.store.list_tasks(tenant_id=user.tenant_id, status=status)
        return {"tasks": tasks, "summary": ctx.store.task_summary(user.tenant_id)}

    @app.post("/api/compliance/findings/{finding_key}/task")
    def create_task(
        finding_key: str,
        body: TaskIn,
        user: CurrentUser = Depends(require_roles("admin", "analyst")),
    ) -> dict[str, Any]:
        """派整改任务：同一 finding 只保留一个活跃任务，重复派发更新原任务。"""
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
        """更新任务状态/负责人/截止日期；状态与日期都先校验再写。"""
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
        """合规态势一页视图：控制项 + 未映射 + 任务汇总 + 发现汇总。"""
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
        return FileResponse(STATIC_DIR / "runs.html", headers={"Cache-Control": "no-store"})

    @app.get("/api/runs")
    def list_runs(
        limit: int = Query(default=100, ge=1, le=500),
        user: CurrentUser = Depends(require_user),
    ) -> dict[str, Any]:
        """本租户运行列表（按 started_at 倒序），带 token/成本汇总字段。"""
        return {
            "runs": ctx.store.list_runs(tenant_id=user.tenant_id, limit=limit)
        }

    @app.get("/api/runs/{run_id}")
    def get_run(
        run_id: str, user: CurrentUser = Depends(require_user)
    ) -> dict[str, Any]:
        """单次运行 + 节点时间线（run_steps），排障/演示用。"""
        run = ctx.store.get_run(run_id, tenant_id=user.tenant_id)
        if run is None:
            raise HTTPException(status_code=404, detail="run not found")
        return {"run": run, "steps": ctx.store.get_run_steps(run_id)}

    @app.get("/api/usage")
    def usage(user: CurrentUser = Depends(require_user)) -> dict[str, Any]:
        """用量汇总：最近 1000 次运行的 token/成本 + 当前预算配置。"""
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


