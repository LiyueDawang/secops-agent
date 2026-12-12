"""审批令牌：HMAC 签名，绑定 case / 工具 / 目标 / 过期时间。

这是 P2.3 的本地“网关边界”：Agent 不能直接调高危工具，必须拿审批后签发的令牌。
生产替换成 MCP-Guard 的审批令牌（同样绑定会话 + 工具 + 发起人 + jti）。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
import uuid

SECRET_ENV = "SECOPS_TOOL_SECRET"
DEV_SECRET = "secops-dev-tool-secret-change-me"


def _secret() -> bytes:
    return os.environ.get(SECRET_ENV, DEV_SECRET).encode("utf-8")


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + padding)


def issue_approval(
    case_id: str, tool: str, target: str, ttl_seconds: int = 300
) -> str:
    payload = {
        "case_id": case_id,
        "tool": tool,
        "target": target,
        "exp": int(time.time()) + ttl_seconds,
        "jti": uuid.uuid4().hex,
    }
    body = _b64encode(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    )
    signature = hmac.new(_secret(), body.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{body}.{signature}"


def verify_approval(
    token: str, case_id: str, tool: str, target: str
) -> tuple[bool, str]:
    try:
        body, signature = token.split(".", 1)
    except (AttributeError, ValueError):
        return False, "令牌格式错误"

    expected = hmac.new(_secret(), body.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        return False, "签名错误"

    try:
        payload = json.loads(_b64decode(body))
    except (ValueError, json.JSONDecodeError):
        return False, "载荷损坏"

    if payload.get("case_id") != case_id:
        return False, "案件不匹配"
    if payload.get("tool") != tool:
        return False, "工具不匹配"
    if payload.get("target") != target:
        return False, "目标不匹配"
    if int(payload.get("exp", 0)) < int(time.time()):
        return False, "令牌已过期"
    return True, ""
