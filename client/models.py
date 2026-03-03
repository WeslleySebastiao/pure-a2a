"""
Modelos A2A reutilizados no client.
Espelha server/core/models.py — mantém o client independente do server.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Annotated, Any, Literal, Optional, Union

from pydantic import BaseModel, Field


class TextPart(BaseModel):
    type: Literal["text"] = "text"
    text: str
    metadata: Optional[dict[str, Any]] = None


class FileContent(BaseModel):
    name: Optional[str] = None
    mime_type: Optional[str] = Field(None, alias="mimeType")
    bytes: Optional[str] = None
    uri: Optional[str] = None

    model_config = {"populate_by_name": True}


class FilePart(BaseModel):
    type: Literal["file"] = "file"
    file: FileContent
    metadata: Optional[dict[str, Any]] = None


class DataPart(BaseModel):
    type: Literal["data"] = "data"
    data: dict[str, Any]
    metadata: Optional[dict[str, Any]] = None


Part = Annotated[
    Union[TextPart, FilePart, DataPart],
    Field(discriminator="type"),
]


class Message(BaseModel):
    role: Literal["user", "agent"]
    parts: list[Part]
    metadata: Optional[dict[str, Any]] = None


class TaskState(str, Enum):
    SUBMITTED = "submitted"
    WORKING = "working"
    INPUT_REQUIRED = "input-required"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELED = "canceled"


class TaskStatus(BaseModel):
    state: TaskState
    message: Optional[Message] = None
    timestamp: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


class Artifact(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    parts: list[Part]
    index: int = 0
    metadata: Optional[dict[str, Any]] = None

    model_config = {"populate_by_name": True}


class Task(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    session_id: Optional[str] = Field(None, alias="sessionId")
    status: TaskStatus
    artifacts: list[Artifact] = Field(default_factory=list)
    history: list[Message] = Field(default_factory=list)
    metadata: Optional[dict[str, Any]] = None

    model_config = {"populate_by_name": True}


class AgentCapabilities(BaseModel):
    streaming: bool = True
    push_notifications: bool = Field(False, alias="pushNotifications")
    state_transition_history: bool = Field(True, alias="stateTransitionHistory")

    model_config = {"populate_by_name": True}


class AgentSkill(BaseModel):
    id: str
    name: str
    description: str
    tags: list[str] = Field(default_factory=list)
    examples: list[str] = Field(default_factory=list)

    model_config = {"populate_by_name": True}


class AgentCard(BaseModel):
    name: str
    description: str
    url: str
    version: str = "1.0.0"
    capabilities: AgentCapabilities = Field(default_factory=AgentCapabilities)
    skills: list[AgentSkill] = Field(default_factory=list)

    model_config = {"populate_by_name": True}
