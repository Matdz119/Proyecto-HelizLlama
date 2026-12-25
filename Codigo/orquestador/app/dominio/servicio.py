"""Caso de uso principal: responder una pregunta sobre un curso."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime, timezone
from time import perf_counter
from zoneinfo import ZoneInfo

from . import guardrails, prompts
from .modelos import Identidad, Latencias, Respuesta
from .puertos import (ContentSourcePort, DialogoPort, EmbeddingPort, LLMPort,
                      VectorStorePort)

log = logging.getLogger("helizllama")


def _ms(desde: float) -> int:
    return round((perf_counter() - desde) * 1000)


class ServicioRAG:
    def __init__(self, embeddings: EmbeddingPort, llm: LLMPort, almacen: VectorStorePort,
                 dialogo: DialogoPort, contenido: ContentSourcePort, *, k: int = 5,
                 distancia_max: float = 0.65, zona: str = "America/Guayaquil",
                 reloj: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self.embeddings, self.llm, self.almacen = embeddings, llm, almacen
        self.dialogo, self.contenido = dialogo, contenido
        self.k, self.distancia_max = k, distancia_max
        self.zona, self.reloj = ZoneInfo(zona), reloj

    async def responder(self, quien: Identidad, pregunta: str) -> Respuesta:
        inicio = perf_counter()
        respuesta = await self._resolver(quien, pregunta)
        respuesta.latencias.total = _ms(inicio)
        try:
            respuesta.mensaje_id = await self.dialogo.guardar(quien, pregunta, respuesta)
        except Exception:
            # Perder una metrica es aceptable; dejar al usuario sin respuesta, no.
            log.exception("no se pudo guardar el intercambio")
        return respuesta

    async def _resolver(self, quien: Identidad, pregunta: str) -> Respuesta:
        bloqueo = guardrails.revisar_pregunta(pregunta)
        if bloqueo:
            motivo, texto = bloqueo
            return Respuesta(texto, motivo, "guardrail", fuera_de_contexto=False)

        lat = Latencias()
        curso = await self.contenido.curso(quien.curso_id)

        t = perf_counter()
        vector = await self.embeddings.vectorizar(pregunta)
        lat.embedding = _ms(t)

        t = perf_counter()
        fragmentos = await self.almacen.buscar(
            quien.curso_id, vector, self.k, self.distancia_max,
            incluir_ocultos=quien.rol.es_docente)
        lat.busqueda = _ms(t)

        # Compuerta semantica: sin material suficiente no se llama al modelo.
        if not fragmentos:
            return Respuesta(guardrails.SIN_MATERIAL, "sin_contexto", "sin-contexto",
                             fuera_de_contexto=True, latencias=lat)

        prompt = prompts.construir(curso.nombre, await self._instrucciones(quien, curso),
                                   prompts.contexto(fragmentos), pregunta)
        t = perf_counter()
        gen = await self.llm.generar(prompt)
        if not guardrails.parece_espanol(gen.texto):
            gen = await self.llm.generar(prompt + " (en español)")
        lat.llm = _ms(t)

        texto = guardrails.limpiar_respuesta(gen.texto)
        if not texto or not guardrails.parece_espanol(texto):
            return Respuesta(guardrails.SIN_MATERIAL, "respuesta_invalida", self.llm.modelo,
                             fuera_de_contexto=True, latencias=lat)

        no_sabe = guardrails.declara_sin_saber(texto)
        return Respuesta(texto, "rag", self.llm.modelo, no_sabe,
                         [] if no_sabe else fragmentos, lat,
                         gen.tokens_entrada, gen.tokens_salida)

    async def _instrucciones(self, quien: Identidad, curso) -> str:
        """Enrutador por rol: el docente recibe ademas las cifras del curso."""
        docente = quien.rol.es_docente
        tareas = [self.almacen.calendario(curso.id, incluir_ocultos=docente)]
        if docente:
            tareas += [self.almacen.entregas(curso.id), self.dialogo.uso(curso.id)]
        datos = await asyncio.gather(*tareas, return_exceptions=True)
        for d in datos:
            if isinstance(d, BaseException):
                log.warning("bloque omitido: %s", type(d).__name__)
        datos = [None if isinstance(d, BaseException) else d for d in datos]

        bloques = [prompts.DOCENTE if docente else prompts.ESTUDIANTE,
                   prompts.bloque_calendario(datos[0] or [], self.reloj(), self.zona)]
        if docente:
            bloques += [prompts.bloque_matricula(curso), prompts.bloque_entregas(datos[1] or []),
                        prompts.bloque_uso(datos[2]) if datos[2] else ""]
        return "\n\n".join(b for b in bloques if b)
