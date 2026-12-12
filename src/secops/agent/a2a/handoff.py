"""显式 handoff 契约：把任务交给子图/专家，状态可查、可恢复、幂等。

四件里的第 4 件：主流程把 task 交给子图，子图回传 artifact；
handoff 条件显式（should_handoff），不允许"模型自己决定要不要委托"。

幂等：同一 task_id 重复 delegate 不会重跑 handler（返回已有终态），
这是为了对齐"消息重投/进程重启"场景；handler 异常时任务 failed，
由编排层决定降级（当前策略：降级为人工调查，不阻塞主流程）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from .models import Artifact, FAILED, MessagePart, Task

Handler = Callable[[dict[str, Any]], dict[str, Any]]


@dataclass
class TaskStore:
    """进程内任务表；真实部署可换成 DB 表（接口不变）。"""

    _tasks: dict[str, Task] = field(default_factory=dict)

    def create(self, task_id: str, context_id: str, skill_id: str) -> Task:
        """按 task_id 幂等创建：已存在直接返回（不重置状态）。"""
        task = self._tasks.get(task_id)
        if task is None:
            task = Task(task_id=task_id, context_id=context_id, skill_id=skill_id)
            self._tasks[task_id] = task
        return task

    def get(self, task_id: str) -> Task | None:
        return self._tasks.get(task_id)

    def all(self) -> list[Task]:
        return list(self._tasks.values())


class HandoffContract:
    """注册 skill → handler，并把委托收敛成 Task 状态机。"""

    def __init__(self, store: TaskStore | None = None) -> None:
        self.store = store or TaskStore()
        self._handlers: dict[str, Handler] = {}

    def register(self, skill_id: str, handler: Handler) -> None:
        if skill_id in self._handlers:
            raise ValueError(f"skill 已注册: {skill_id}")
        self._handlers[skill_id] = handler

    def delegate(
        self,
        task_id: str,
        context_id: str,
        skill_id: str,
        payload: dict[str, Any],
        artifact_name: str = "result",
    ) -> Task:
        """执行一次 handoff：submitted → working → completed/failed。"""
        task = self.store.create(task_id, context_id, skill_id)
        if task.terminal:
            return task  # 幂等：已完成/失败的任务不重跑
        handler = self._handlers.get(skill_id)
        if handler is None:
            task.fail(f"unknown_skill:{skill_id}")
            return task

        task.start()
        try:
            result = handler(payload)
        except Exception as exc:  # noqa: BLE001 - 失败必须落到任务状态
            task.fail(str(exc))
            return task

        if not isinstance(result, dict):
            task.fail("handler 返回非 dict")
            return task
        artifact = Artifact(
            artifact_id=f"{task_id}-artifact-1",
            name=artifact_name,
            parts=[MessagePart("data", data=result)],
        )
        task.complete([artifact])
        return task


def should_handoff(plan: dict[str, Any], route: str | None = None) -> bool:
    """显式 handoff 条件：决策为 investigate（可选限定路由为 triage/investigation）。"""
    if plan.get("decision") != "investigate":
        return False
    return route is None or route in ("triage", "investigation")
