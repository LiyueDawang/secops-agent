"""登录 token：HMAC 签名，带过期时间、租户与角色。

不是 JWT，但结构一样（base64(payload).hmac）；够用且零依赖。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
import uuid

SECRET_ENV = "SECOPS_AUTH_SECRET"
DEV_SECRET = "secops-dev-auth-secret-change-me"


class TokenError(ValueError):
    pass


def _secret() -> bytes:
    return os.environ.get(SECRET_ENV, DEV_SECRET).encode("utf-8")


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def issue_token(
    username: str,
    tenant_id: str,
    role: str,
    ttl_seconds: int = 28800,
) -> str:
    payload = {
        "sub": username,
        "tenant": tenant_id,
        "role": role,
        "iat": int(time.time()),
        "exp": int(time.time()) + ttl_seconds,
        "jti": uuid.uuid4().hex,
    }
    body = _b64(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signature = hmac.new(_secret(), body.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{body}.{signature}"


def verify_token(token: str) -> dict:
    try:
        body, signature = token.split(".", 1)
    except (AttributeError, ValueError):
        raise TokenError("token 格式错误") from None

    expected = hmac.new(_secret(), body.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        raise TokenError("token 签名错误")

    try:
        payload = json.loads(_unb64(body))
    except (ValueError, json.JSONDecodeError):
        raise TokenError("token 载荷损坏") from None

    if int(payload.get("exp", 0)) < int(time.time()):
        raise TokenError("token 已过期")
    for key in ("sub", "tenant", "role"):
        if not payload.get(key):
            raise TokenError("token 缺少字段")
    return payload
