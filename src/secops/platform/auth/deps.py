"""认证依赖：从 Authorization: Bearer 解析当前用户。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from fastapi import Depends, HTTPException, Request

from secops.platform.auth.tokens import TokenError, verify_token

ROLES = {"admin", "analyst", "auditor", "viewer"}


@dataclass(frozen=True)
class CurrentUser:
    username: str
    tenant_id: str
    role: str


def require_user(request: Request) -> CurrentUser:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="缺少 Bearer token")
    try:
        payload = verify_token(header[7:].strip())
    except TokenError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc

    store = request.app.state.ctx.store
    user = store.get_user(payload["sub"])
    if user is None or not user["active"]:
        raise HTTPException(status_code=401, detail="用户不存在或已禁用")
    return CurrentUser(
        username=user["username"],
        tenant_id=user["tenant_id"],
        role=user["role"],
    )


def require_roles(*roles: str) -> Callable:
    allowed = set(roles)

    def dependency(user: CurrentUser = Depends(require_user)) -> CurrentUser:
        if user.role not in allowed:
            raise HTTPException(status_code=403, detail="权限不足")
        return user

    return dependency
