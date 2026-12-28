"""Puertos: lo que el dominio necesita del exterior, sin decir como se hace."""
from __future__ import annotations

from typing import Any, Protocol

from .modelos import (Actividad, Curso, Entregas, Fragmento, Generacion,
                      Identidad, Respuesta, UsoCurso)


class EmbeddingPort(Protocol):
    async def vectorizar(self, texto: str) -> list[float]: ...


class LLMPort(Protocol):
    modelo: str

    async def generar(self, prompt: str) -> Generacion: ...


class VectorStorePort(Protocol):
    async def buscar(self, curso_id: int, vector: list[float], k: int,
                     distancia_max: float, incluir_ocultos: bool) -> list[Fragmento]: ...

    async def calendario(self, curso_id: int, incluir_ocultos: bool) -> list[Actividad]: ...

    async def entregas(self, curso_id: int) -> list[Entregas]: ...


class DialogoPort(Protocol):
    async def guardar(self, quien: Identidad, pregunta: str, respuesta: Respuesta) -> int: ...

    async def valorar(self, quien: Identidad, mensaje_id: int, util: bool,
                      comentario: str) -> bool: ...

    async def uso(self, curso_id: int) -> UsoCurso: ...


class ContentSourcePort(Protocol):
    """Contenido de Moodle, solo lectura."""
    async def curso(self, curso_id: int) -> Curso: ...


class IndexadorPort(Protocol):
    async def solicitar(self, curso_id: int, rehacer: bool,
                        solo_cambios: bool = False) -> tuple[int, bool]: ...

    async def estado(self, curso_id: int, trabajo_id: int) -> dict[str, Any] | None: ...
