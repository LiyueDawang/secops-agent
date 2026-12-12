"""运行取消：协作式取消，节点边界检查。

不强行杀线程（Python 线程杀不掉），而是在每个节点开始前检查事件；
取消请求到达后，最多等到当前节点结束。
"""

from __future__ import annotations

import threading
from typing import Any, Callable

NodeFn = Callable[[dict[str, Any]], dict[str, Any]]


class RunCancelled(RuntimeError):
    """用户取消了一次正在运行的任务。"""


class CancelRegistry:
    def __init__(self) -> None:
        self._events: dict[str, threading.Event] = {}
        self._lock = threading.Lock()

    def begin(self, run_id: str) -> threading.Event:
        event = threading.Event()
        with self._lock:
            self._events[run_id] = event
        return event

    def end(self, run_id: str) -> None:
        with self._lock:
            self._events.pop(run_id, None)

    def request(self, run_id: str) -> bool:
        with self._lock:
            event = self._events.get(run_id)
        if event is None:
            return False
        event.set()
        return True

    def is_cancelled(self, run_id: str) -> bool:
        with self._lock:
            event = self._events.get(run_id)
        return bool(event and event.is_set())

    def wrap_node(self, node: str, fn: NodeFn) -> NodeFn:
        def wrapper(state: dict[str, Any]) -> dict[str, Any]:
            run_id = str(state.get("case_id") or "")
            if self.is_cancelled(run_id):
                raise RunCancelled(f"run {run_id} cancelled before {node}")
            return fn(state)

        return wrapper
