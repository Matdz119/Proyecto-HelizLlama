"""Tipos del dominio. No dependen de FastAPI, PostgreSQL ni Ollama."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum


class Rol(StrEnum):
    ESTUDIANTE = "student"
    DOCENTE = "editingteacher"
    GESTOR = "manager"

    @property
    def es_docente(self) -> bool:
        return self is not Rol.ESTUDIANTE


@dataclass(frozen=True)
class Identidad:
    """Quien pregunta, segun el token firmado por Moodle."""
    usuario: str
    curso_id: int
    rol: Rol


@dataclass(frozen=True)
class Curso:
    id: int
    nombre: str
    estudiantes: int
    docentes: int


@dataclass(frozen=True)
class Fragmento:
    chunk_id: int
    version_id: int
    texto: str
    distancia: float
    titulo: str
    tipo: str
    seccion: str
    cmid: int
    url: str
    paginas: int = 0
    truncado: bool = False

    @property
    def similitud(self) -> float:
        return round(1.0 - self.distancia, 4)


@dataclass(frozen=True)
class Actividad:
    titulo: str
    entrega: datetime
    limite: datetime | None


@dataclass(frozen=True)
class Entregas:
    titulo: str
    matriculados: int
    entregadas: int
    borradores: int


@dataclass(frozen=True)
class UsoCurso:
    """Uso del asistente en el curso. Solo cifras agregadas."""
    consultas: int
    sin_respuesta: int
    mas_citados: list[tuple[str, int]] = field(default_factory=list)


@dataclass(frozen=True)
class Generacion:
    texto: str
    tokens_entrada: int | None = None
    tokens_salida: int | None = None


@dataclass
class Latencias:
    """Milisegundos por etapa. recuperacion = embedding + busqueda."""
    embedding: int = 0
    busqueda: int = 0
    llm: int = 0
    total: int = 0

    @property
    def recuperacion(self) -> int:
        return self.embedding + self.busqueda


@dataclass
class Respuesta:
    texto: str
    modo: str
    modelo: str
    fuera_de_contexto: bool
    fragmentos: list[Fragmento] = field(default_factory=list)
    latencias: Latencias = field(default_factory=Latencias)
    tokens_entrada: int | None = None
    tokens_salida: int | None = None
    mensaje_id: int | None = None


class ModeloNoDisponible(Exception):
    """Ollama no responde, o la cola esta llena."""


class CursoInexistente(Exception):
    pass
