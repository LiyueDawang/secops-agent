"""A2A HTTP 服务端：固定五端点（ADR-0015 锁定，不膨胀）。

端点：
    GET  /.well-known/agent-card.json   Agent Card（agent.json 为兼容别名）
    POST /tasks                         创建 task（task_id = case_id）
    GET  /tasks/{task_id}               查询状态/artifact（input-required 时带审批 payload）
    POST /tasks/{task_id}/resume        审批结论回传，恢复 task
    POST /tasks/{task_id}/cancel        取消（运行中协作式；审批态置 cancelled）

这不是 A2A 线协议（spec 是 JSON-RPC + SSE）：我们是 REST 语义映射，
不做服务发现/流式/鉴权/完整错误码/多 Agent 互操作。
鉴权仅演示级：默认 `X-Tenant-Id: t1`，生产必须加 token/双向 TLS（见 ADR-0015）。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from .card import default_card
from .executor import A2AExecutor, A2ATaskNotFound, A2ATaskStateError


class TaskCreateIn(BaseModel):
    """创建 task：task_id 可选（默认生成），alert 结构由分诊 normalize 校验。"""

    task_id: str | None = Field(default=None, max_length=128)
    tenant_id: str | None = None
    alert: dict[str, Any]


class ResumeIn(BaseModel):
    """审批结论；approver 仅用于演示，生产应从 token 取。"""

    approved: bool
    approver: str = "a2a-client"
    note: str = ""


def build_a2a_router(executor: A2AExecutor) -> APIRouter:
    """构造 A2A 路由；executor 由装配根注入（不 import domain）。"""
    router = APIRouter(tags=["a2a"])

    def _tenant(tenant_header: str | None, body_tenant: str | None = None) -> str:
        return (tenant_header or body_tenant or "t1").strip() or "t1"

    def _task_id(body: TaskCreateIn) -> str:
        return body.task_id or f"TASK-{__import__('uuid').uuid4().hex[:10].upper()}"

    def _wrap(call):
        try:
            return call()
        except A2ATaskNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except A2ATaskStateError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.get("/.well-known/agent-card.json")
    def agent_card() -> dict[str, Any]:
        return default_card().to_dict()

    @router.get("/.well-known/agent.json")
    def agent_card_alias() -> dict[str, Any]:
        """兼容别名（spec 用 agent-card.json）；两个路径返回同一份卡。"""
        return default_card().to_dict()

    @router.post("/tasks")
    def create_task(
        body: TaskCreateIn,
        x_tenant_id: str | None = Header(default=None, alias="X-Tenant-Id"),
    ) -> dict[str, Any]:
        tenant = _tenant(x_tenant_id, body.tenant_id)
        task_id = _task_id(body)
        return _wrap(lambda: executor.create_task(task_id, tenant, body.alert))

    @router.get("/tasks/{task_id}")
    def get_task(
        task_id: str,
        x_tenant_id: str | None = Header(default=None, alias="X-Tenant-Id"),
    ) -> dict[str, Any]:
        return _wrap(lambda: executor.get_task(task_id, _tenant(x_tenant_id)))

    @router.post("/tasks/{task_id}/resume")
    def resume_task(
        task_id: str,
        body: ResumeIn,
        x_tenant_id: str | None = Header(default=None, alias="X-Tenant-Id"),
    ) -> dict[str, Any]:
        return _wrap(
            lambda: executor.resume(
                task_id,
                _tenant(x_tenant_id),
                body.approved,
                body.approver,
                body.note,
            )
        )

    @router.post("/tasks/{task_id}/cancel")
    def cancel_task(
        task_id: str,
        x_tenant_id: str | None = Header(default=None, alias="X-Tenant-Id"),
    ) -> dict[str, Any]:
        return _wrap(lambda: executor.cancel(task_id, _tenant(x_tenant_id)))

    return router
