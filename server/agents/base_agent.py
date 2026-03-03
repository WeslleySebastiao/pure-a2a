"""
Base Agent — Interface abstrata que todos os agentes especialistas implementam.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import AsyncGenerator

from ..core.models import Artifact, Message, Task, TaskState


class TaskUpdate:
    """Representa uma atualização de estado da task enviada pelo agente."""

    def __init__(
        self,
        state: TaskState,
        message: Message | None = None,
        artifact: Artifact | None = None,
    ) -> None:
        self.state = state
        self.message = message
        self.artifact = artifact


class BaseAgent(ABC):
    """
    Interface base para todos os agentes A2A.

    Cada agente deve definir seu skill_id, name, description, tags e examples,
    e implementar o método `process()` que produz TaskUpdates via async generator.
    """

    skill_id: str
    skill_name: str
    skill_description: str
    skill_tags: list[str] = []
    skill_examples: list[str] = []

    @abstractmethod
    async def process(
        self,
        task: Task,
        message: Message,
    ) -> AsyncGenerator[TaskUpdate, None]:
        """
        Processa a mensagem do usuário e emite updates da task.

        Deve emitir pelo menos:
        - TaskUpdate(state=WORKING) para indicar que começou
        - TaskUpdate(state=COMPLETED, artifact=...) com o resultado
        Ou:
        - TaskUpdate(state=FAILED, message=...) em caso de erro
        """
        ...
