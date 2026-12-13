"""A2A HTTP 客户端：发现 card、建 task、查状态、resume、cancel。

默认用 urllib（零额外依赖）；测试可注入 transport，把请求直接路由到
FastAPI TestClient，做"真客户端逻辑 + 真服务端逻辑"的 loopback 集成，
不需要起真实端口。
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Callable

Transport = Callable[[str, str, dict[str, Any] | None], tuple[int, Any]]


class A2AClientError(RuntimeError):
    """非 2xx 响应；带上状态码与服务端 detail，便于调用方降级。"""

    def __init__(self, status: int, payload: Any) -> None:
        self.status = status
        self.payload = payload
        detail = payload.get("detail") if isinstance(payload, dict) else payload
        super().__init__(f"A2A HTTP {status}: {detail}")


class A2AClient:
    def __init__(
        self,
        base_url: str,
        tenant_id: str = "t1",
        timeout: float = 10.0,
        transport: Transport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.tenant_id = tenant_id
        self.timeout = timeout
        self._transport = transport

    # -- 底层 -------------------------------------------------------------
    def _urllib_transport(
        self, method: str, path: str, body: dict[str, Any] | None
    ) -> tuple[int, Any]:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        request = urllib.request.Request(
            self.base_url + path,
            data=data,
            headers={
                "Content-Type": "application/json",
                "X-Tenant-Id": self.tenant_id,
            },
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                payload = json.loads(exc.read().decode("utf-8"))
            except Exception:  # noqa: BLE001 - 非 JSON 错误体
                payload = {"detail": str(exc)}
            return exc.code, payload
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return 0, {"detail": f"A2A 服务不可用: {exc}"}

    def _request(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        status, payload = (self._transport or self._urllib_transport)(method, path, body)
        if status < 200 or status >= 300:
            raise A2AClientError(status, payload)
        return payload

    # -- 五个端点 ---------------------------------------------------------
    def agent_card(self) -> dict[str, Any]:
        return self._request("GET", "/.well-known/agent-card.json")

    def create_task(
        self,
        alert: dict[str, Any],
        task_id: str | None = None,
        tenant_id: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"alert": alert, "tenant_id": tenant_id or self.tenant_id}
        if task_id:
            body["task_id"] = task_id
        return self._request("POST", "/tasks", body)

    def get_task(self, task_id: str) -> dict[str, Any]:
        return self._request("GET", f"/tasks/{task_id}")

    def resume(
        self,
        task_id: str,
        approved: bool,
        approver: str = "a2a-client",
        note: str = "",
    ) -> dict[str, Any]:
        return self._request(
            "POST",
            f"/tasks/{task_id}/resume",
            {"approved": approved, "approver": approver, "note": note},
        )

    def cancel(self, task_id: str) -> dict[str, Any]:
        return self._request("POST", f"/tasks/{task_id}/cancel", None)
