from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Curso = Annotated[int, Field(gt=0, strict=True)]


class _Entrada(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChatEntrada(_Entrada):
    course_id: Curso
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    # Para la evaluacion con RAGAS. Solo se acepta en docentes y gestores.
    include_contexts: bool = False


class Fuente(BaseModel):
    title: str
    url: str
    type: str
    similarity: float


class Tiempos(BaseModel):
    embedding_ms: int
    search_ms: int
    retrieval_ms: int
    llm_ms: int
    total_ms: int


class ChatSalida(BaseModel):
    answer: str
    mode: str
    model: str
    out_of_context: bool
    message_id: int | None
    sources: list[Fuente]
    latency: Tiempos
    contexts: list[str] | None = None


class IndexEntrada(_Entrada):
    course_id: Curso
    rebuild: bool = False
    # Usado por los eventos y la revision diaria: no crea una version si nada cambio.
    only_if_changed: bool = False


class IndexSalida(BaseModel):
    job_id: int
    status: Literal["accepted", "already_running"]


class TrabajoSalida(BaseModel):
    job_id: int
    status: str
    version_id: int | None
    queued_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


class FeedbackEntrada(_Entrada):
    course_id: Curso
    message_id: Annotated[int, Field(gt=0, strict=True)]
    useful: Annotated[bool, Field(strict=True)]
    comment: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""


class FeedbackSalida(BaseModel):
    saved: bool


class Salud(BaseModel):
    status: Literal["ok", "degraded", "down"]
    database: bool
    ollama: bool
