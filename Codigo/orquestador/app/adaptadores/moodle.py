"""Moodle en solo lectura y el indexador existente, ejecutados fuera del bucle async."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from indexador import Indexador
from moodle_ro import MoodleLectura

from ..dominio.modelos import Curso, CursoInexistente
from .pgvector import PgvectorAdapter

log = logging.getLogger("helizllama")

_VIGENCIA = 120  # segundos que se recuerda el nombre y la matricula de un curso


class MoodleAdapter:
    def __init__(self) -> None:
        self._cache: dict[int, tuple[float, Curso]] = {}

    async def curso(self, curso_id: int) -> Curso:
        previo = self._cache.get(curso_id)
        if previo and time.monotonic() - previo[0] < _VIGENCIA:
            return previo[1]
        curso = await asyncio.to_thread(self._leer, curso_id)
        self._cache[curso_id] = (time.monotonic(), curso)
        return curso

    @staticmethod
    def _leer(curso_id: int) -> Curso:
        with MoodleLectura() as m:
            c = m.curso(curso_id)
            if not c:
                raise CursoInexistente(curso_id)
            filas = m._consultar(
                f"""SELECT r.shortname AS rol, COUNT(DISTINCT ue.userid) AS n
                      FROM {m.p}user_enrolments ue
                      JOIN {m.p}enrol e ON e.id = ue.enrolid
                      JOIN {m.p}context x ON x.instanceid = e.courseid AND x.contextlevel = 50
                      JOIN {m.p}role_assignments ra ON ra.contextid = x.id AND ra.userid = ue.userid
                      JOIN {m.p}role r ON r.id = ra.roleid
                     WHERE e.courseid = %s AND ue.status = 0 GROUP BY r.shortname""", (curso_id,))
        n = {f["rol"]: int(f["n"]) for f in filas}
        return Curso(curso_id, c["fullname"], n.get("student", 0),
                     n.get("editingteacher", 0) + n.get("teacher", 0))


class _IndexadorConTrabajo(Indexador):
    """Usa un trabajo ya registrado, para poder devolver su id de inmediato."""
    trabajo: int | None = None

    def abrir_trabajo(self, course_id: int) -> int:
        if self.trabajo is None:
            self.trabajo = super().abrir_trabajo(course_id)
        return self.trabajo


class IndexadorAdapter:
    def __init__(self, bd: PgvectorAdapter) -> None:
        self.bd = bd
        self._uno = asyncio.Lock()       # un curso a la vez
        self._registro = asyncio.Lock()
        self._activos: dict[int, int] = {}
        self._tareas: set[asyncio.Task[None]] = set()

    async def cerrar_huerfanos(self) -> None:
        """Al arrancar no puede haber trabajos en curso: los que haya se cortaron."""
        def _cerrar() -> int:
            idx = Indexador()
            try:
                with idx.pg.cursor() as cur:
                    cur.execute("""UPDATE rag_knowledge.indexing_jobs
                                      SET job_status = 'failed', completed_at = now(),
                                          error_message = 'interrumpido por un reinicio'
                                    WHERE job_status IN ('pending', 'processing')""")
                    n = cur.rowcount
                idx.pg.commit()
                return n
            finally:
                idx.cerrar()
        n = await asyncio.to_thread(_cerrar)
        if n:
            log.warning("%d trabajos de indexacion interrumpidos", n)

    async def solicitar(self, curso_id: int, rehacer: bool) -> tuple[int, bool]:
        async with self._registro:
            if curso_id in self._activos:
                return self._activos[curso_id], False
            idx = await asyncio.to_thread(_IndexadorConTrabajo)
            try:
                trabajo = await asyncio.to_thread(idx.abrir_trabajo, curso_id)
            except BaseException:
                idx.cerrar()
                raise
            self._activos[curso_id] = trabajo
        tarea = asyncio.create_task(self._ejecutar(idx, curso_id, rehacer))
        self._tareas.add(tarea)
        tarea.add_done_callback(self._tareas.discard)
        return trabajo, True

    async def _ejecutar(self, idx: _IndexadorConTrabajo, curso_id: int, rehacer: bool) -> None:
        def _correr() -> None:
            with MoodleLectura() as m:
                idx.indexar_curso(m, curso_id, rehacer=rehacer)
        try:
            async with self._uno:
                await asyncio.to_thread(_correr)
        except Exception as e:
            log.error("indexacion del curso %s fallida: %s", curso_id, type(e).__name__)
            await asyncio.to_thread(idx.cerrar_trabajo, curso_id, idx.trabajo, "failed", None, str(e))
        finally:
            await asyncio.to_thread(idx.cerrar)
            self._activos.pop(curso_id, None)

    async def estado(self, curso_id: int, trabajo_id: int) -> dict[str, Any] | None:
        return await self.bd.trabajo(curso_id, trabajo_id)
