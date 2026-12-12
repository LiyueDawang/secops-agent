"""同步 MCP 客户端：在后台线程跑 asyncio，业务侧直接 call_tool。

MCP SDK 是 async 的；分诊图是 sync 的。这里用"专用事件循环线程 + 常驻 session"
避免每次调用都重启 server。

关键点：
- 事件循环跑在独立 daemon 线程，主线程用 run_coroutine_threadsafe 提交调用；
- 就绪用 threading.Event 同步，启动超时/启动异常都在 start() 抛；
- 调用串行化（_call_lock）：MCP session 不是为并发调用设计的；
- _parse_result 同时兼容 structuredContent 与纯文本 JSON 两种返回。
"""

from __future__ import annotations

import asyncio
import json
import threading
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class MCPToolError(RuntimeError):
    """工具调用失败（server 返回 isError 或协议异常）。"""


class MCPToolClient:
    """常驻 stdio MCP session 的同步封装（start/close/call_tool）。"""

    def __init__(
        self,
        command: str,
        args: list[str],
        env: dict[str, str] | None = None,
        timeout: float = 30.0,
    ) -> None:
        self._command = command
        self._args = args
        self._env = env
        self._timeout = timeout
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run, name="mcp-client", daemon=True)
        self._ready = threading.Event()  # 启动完成（成功或失败）都会 set
        self._stop: asyncio.Event | None = None
        self._session: ClientSession | None = None
        self._error: BaseException | None = None
        self._call_lock = threading.Lock()

    # -- 生命周期 ---------------------------------------------------------
    def start(self) -> "MCPToolClient":
        """启动后台线程并等待 session 就绪；超时/异常直接抛给调用方。"""
        self._thread.start()
        if not self._ready.wait(self._timeout):
            raise TimeoutError("MCP server 启动超时")
        if self._error is not None:
            raise RuntimeError(f"MCP server 启动失败: {self._error}") from self._error
        return self

    def _run(self) -> None:
        """线程入口：建事件循环并跑 _main()，退出时关闭循环。"""
        asyncio.set_event_loop(self._loop)
        self._stop = asyncio.Event()
        try:
            self._loop.run_until_complete(self._main())
        except BaseException as exc:  # noqa: BLE001 - 线程里必须兜住
            self._error = exc
            self._ready.set()
        finally:
            self._loop.close()

    async def _main(self) -> None:
        """async 主体：起 stdio server → initialize → 挂起等 stop 信号。"""
        params = StdioServerParameters(
            command=self._command, args=self._args, env=self._env
        )
        try:
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    self._session = session
                    self._ready.set()
                    assert self._stop is not None
                    await self._stop.wait()
        except BaseException as exc:  # noqa: BLE001
            self._error = exc
            self._ready.set()

    def close(self) -> None:
        """通知事件循环退出并 join 线程；兜底再 stop 一次。"""
        if self._stop is not None and self._thread.is_alive():
            try:
                self._loop.call_soon_threadsafe(self._stop.set)
            except RuntimeError:
                pass
        self._thread.join(timeout=self._timeout)
        if self._thread.is_alive():
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=3)
        self._session = None

    # -- 调用 -------------------------------------------------------------
    def call_tool(
        self, name: str, arguments: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """同步调用工具：把协程提交到后台循环，等结果（超时抛异常）。"""
        if self._session is None:
            raise RuntimeError("MCP client 未启动")
        with self._call_lock:
            future = asyncio.run_coroutine_threadsafe(
                self._session.call_tool(name, arguments or {}), self._loop
            )
            result = future.result(self._timeout)
        return _parse_result(result)


def _parse_result(result: Any) -> dict[str, Any]:
    """把 MCP 返回统一成 dict：优先 structuredContent，其次 JSON 文本。

    server 可能返回三种形态：结构化 dict、JSON 字符串、纯文本；
    解析失败不抛错（读工具），但 isError 一律抛 MCPToolError（写工具）。
    """
    is_error = bool(
        getattr(result, "isError", False) or getattr(result, "is_error", False)
    )
    structured = getattr(result, "structuredContent", None)
    if structured is None:
        structured = getattr(result, "structured_content", None)

    content = getattr(result, "content", None) or []
    texts = [getattr(item, "text", None) for item in content]
    text = next((item for item in texts if item), "")

    if is_error:
        raise MCPToolError(text or "MCP tool returned error")

    if structured is not None:
        if isinstance(structured, dict):
            return structured
        if hasattr(structured, "model_dump"):
            return structured.model_dump()
        return {"value": structured}

    if text:
        try:
            parsed = json.loads(text)
            return parsed if isinstance(parsed, dict) else {"value": parsed}
        except json.JSONDecodeError:
            return {"text": text}
    return {}
