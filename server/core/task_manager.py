"""
Task Manager — Gerencia o ciclo de vida das Tasks A2A em memória.
"""
from __future__ import annotations

import asyncio
import uuid
from typing import Optional

from .logger import get_logger
from .models import (
    Artifact,
    Message,
    Task,
    TaskState,
    TaskStatus,
)

log = get_logger("task_manager")

# Ícones de estado para legibilidade nos logs
_STATE_ICON: dict[TaskState, str] = {
    TaskState.SUBMITTED: "📥",
    TaskState.WORKING: "⚙️ ",
    TaskState.INPUT_REQUIRED: "❓",
    TaskState.COMPLETED: "✅",
    TaskState.FAILED: "❌",
    TaskState.CANCELED: "🚫",
}


class TaskNotFoundError(Exception):
    pass


class InvalidStateTransitionError(Exception):
    pass


# Transições de estado permitidas
VALID_TRANSITIONS: dict[TaskState, set[TaskState]] = {
    TaskState.SUBMITTED: {TaskState.WORKING, TaskState.CANCELED},
    TaskState.WORKING: {
        TaskState.COMPLETED,
        TaskState.FAILED,
        TaskState.INPUT_REQUIRED,
        TaskState.CANCELED,
    },
    TaskState.INPUT_REQUIRED: {TaskState.WORKING, TaskState.CANCELED},
    TaskState.COMPLETED: set(),
    TaskState.FAILED: set(),
    TaskState.CANCELED: set(),
}


class TaskManager:
    def __init__(self) -> None:
        self._tasks: dict[str, Task] = {}
        self._lock = asyncio.Lock()

    async def create_task(
        self,
        message: Message,
        task_id: Optional[str] = None,
        session_id: Optional[str] = None,
    ) -> Task:
        async with self._lock:
            tid = task_id or str(uuid.uuid4())
            task = Task(
                id=tid,
                session_id=session_id,
                status=TaskStatus(state=TaskState.SUBMITTED),
                history=[message],
            )
            self._tasks[tid] = task

        log.info(
            "📥 Task criada  [dim]id=%s session=%s[/dim]",
            tid[:8],
            session_id or "-",
        )
        return task

    async def get_task(self, task_id: str) -> Task:
        async with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                log.warning("Task não encontrada  [dim]id=%s[/dim]", task_id[:8])
                raise TaskNotFoundError(f"Task '{task_id}' not found")
            return task

    async def update_status(
        self,
        task_id: str,
        state: TaskState,
        message: Optional[Message] = None,
    ) -> Task:
        async with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                log.warning("Task não encontrada  [dim]id=%s[/dim]", task_id[:8])
                raise TaskNotFoundError(f"Task '{task_id}' not found")

            current = task.status.state
            if state not in VALID_TRANSITIONS.get(current, set()):
                log.error(
                    "Transição inválida  [dim]id=%s  %s → %s[/dim]",
                    task_id[:8],
                    current.value,
                    state.value,
                )
                raise InvalidStateTransitionError(
                    f"Cannot transition from '{current}' to '{state}'"
                )

            task.status = TaskStatus(state=state, message=message)

            if message and message.role == "agent":
                task.history.append(message)

        icon = _STATE_ICON.get(state, "•")
        log.info(
            "%s %s  [dim]id=%s  %s → %s[/dim]",
            icon,
            state.value.capitalize(),
            task_id[:8],
            current.value,
            state.value,
        )
        return task

    async def add_artifact(self, task_id: str, artifact: Artifact) -> Task:
        async with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                raise TaskNotFoundError(f"Task '{task_id}' not found")
            task.artifacts.append(artifact)

        log.debug(
            "📎 Artifact adicionado  [dim]id=%s  name=%s  parts=%d[/dim]",
            task_id[:8],
            artifact.name or "-",
            len(artifact.parts),
        )
        return task

    async def append_user_message(self, task_id: str, message: Message) -> Task:
        """Adiciona nova mensagem do usuário a uma task existente (multi-turn)."""
        async with self._lock:
            task = self._tasks.get(task_id)
            if task is None:
                raise TaskNotFoundError(f"Task '{task_id}' not found")
            task.history.append(message)

        log.info(
            "💬 Mensagem do usuário (multi-turn)  [dim]id=%s  history=%d msgs[/dim]",
            task_id[:8],
            len(task.history),
        )
        return task

    async def cancel_task(self, task_id: str) -> Task:
        log.info("🚫 Cancelando task  [dim]id=%s[/dim]", task_id[:8])
        return await self.update_status(task_id, TaskState.CANCELED)

    def get_all_tasks(self) -> list[Task]:
        return list(self._tasks.values())
