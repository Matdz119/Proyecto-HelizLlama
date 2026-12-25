"""Adaptador de PostgreSQL + pgvector.

Todas las consultas son parametrizadas y cada transaccion fija el curso con
SET LOCAL, que es lo que leen las politicas de Row Level Security.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from ..config import Ajustes
from ..dominio.modelos import (Actividad, Entregas, Fragmento, Identidad,
                               Respuesta, UsoCurso)

_ENLAZABLES = {"assign", "resource", "page", "forum", "wiki", "quiz", "url",
               "folder", "label", "book"}


def crear_pool(a: Ajustes) -> AsyncConnectionPool:
    return AsyncConnectionPool(
        kwargs={"host": a.pg_host, "port": a.pg_port, "dbname": a.pg_db, "user": a.pg_usuario,
                "password": a.pg_clave.get_secret_value(), "row_factory": dict_row,
                "connect_timeout": 5, "options": "-c statement_timeout=15000"},
        min_size=1, max_size=8, timeout=10, open=False,
        check=AsyncConnectionPool.check_connection)


class PgvectorAdapter:
    def __init__(self, a: Ajustes, pool: AsyncConnectionPool) -> None:
        self.a, self.pool = a, pool

    @asynccontextmanager
    async def _tx(self, curso_id: int, *, escribir: bool = False):
        async with self.pool.connection() as con, con.transaction():
            if not escribir:
                await con.execute("SET TRANSACTION READ ONLY")
            await con.execute("SELECT set_config('app.current_course_id', %s, true)",
                              (str(int(curso_id)),))
            yield con

    def _url(self, tipo: str, cmid: int, curso_id: int) -> str:
        base = self.a.moodle_wwwroot.rstrip("/")
        if cmid > 0 and tipo in _ENLAZABLES:
            return f"{base}/mod/{tipo}/view.php?id={cmid}"
        return f"{base}/course/view.php?id={curso_id}"

    async def disponible(self) -> bool:
        try:
            async with self.pool.connection(timeout=3) as con:
                await con.execute("SELECT 1")
            return True
        except Exception:
            return False

    # ------------------------------------------------------------- lectura --

    async def buscar(self, curso_id: int, vector: list[float], k: int,
                     distancia_max: float, incluir_ocultos: bool) -> list[Fragmento]:
        literal = "[" + ",".join(f"{x:.6f}" for x in vector) + "]"
        async with self._tx(curso_id) as con:
            filas = await (await con.execute(
                """SELECT ch.chunk_id, ch.content_chunk, ch.embedding <=> %(v)s::vector AS distancia,
                          d.version_id, d.document_title, d.module_type, d.section_name,
                          d.moodle_cmid, d.page_count, d.is_truncated
                     FROM rag_knowledge.document_chunks ch
                     JOIN rag_knowledge.course_documents d ON d.document_id = ch.document_id
                     JOIN rag_knowledge.index_versions v ON v.version_id = d.version_id
                     LEFT JOIN rag_chronology.course_activities a
                            ON a.moodle_course_id = d.moodle_course_id
                           AND a.moodle_cmid = d.moodle_cmid
                    WHERE ch.moodle_course_id = %(c)s
                      AND v.index_status = 'active'
                      AND (%(ocultos)s OR COALESCE(a.is_visible, false))
                    ORDER BY ch.embedding <=> %(v)s::vector
                    LIMIT %(k)s""",
                {"v": literal, "c": curso_id, "ocultos": incluir_ocultos, "k": k})).fetchall()
        return [Fragmento(
            chunk_id=f["chunk_id"], version_id=f["version_id"], texto=f["content_chunk"],
            distancia=float(f["distancia"]), titulo=f["document_title"], tipo=f["module_type"],
            seccion=f["section_name"] or "", cmid=f["moodle_cmid"],
            url=self._url(f["module_type"], f["moodle_cmid"], curso_id),
            paginas=f["page_count"] or 0, truncado=bool(f["is_truncated"]))
            for f in filas if float(f["distancia"]) <= distancia_max]

    async def calendario(self, curso_id: int, incluir_ocultos: bool) -> list[Actividad]:
        async with self._tx(curso_id) as con:
            filas = await (await con.execute(
                """SELECT a.activity_title, s.due_date, s.cutoff_date
                     FROM rag_chronology.course_activities a
                     JOIN rag_chronology.activity_schedules s ON s.activity_id = a.activity_id
                    WHERE a.moodle_course_id = %s AND (%s OR a.is_visible)
                      AND s.due_date IS NOT NULL
                    ORDER BY s.due_date""", (curso_id, incluir_ocultos))).fetchall()
        return [Actividad(f["activity_title"], f["due_date"], f["cutoff_date"]) for f in filas]

    async def entregas(self, curso_id: int) -> list[Entregas]:
        async with self._tx(curso_id) as con:
            filas = await (await con.execute(
                """SELECT a.activity_title, s.enrolled_students_count AS m,
                          s.submitted_count AS e, s.draft_count AS b
                     FROM rag_chronology.course_activities a
                     JOIN rag_chronology.activity_submission_stats s ON s.activity_id = a.activity_id
                    WHERE a.moodle_course_id = %s ORDER BY a.activity_title""",
                (curso_id,))).fetchall()
        return [Entregas(f["activity_title"], f["m"] or 0, f["e"] or 0, f["b"] or 0) for f in filas]

    async def uso(self, curso_id: int) -> UsoCurso:
        async with self._tx(curso_id) as con:
            t = await (await con.execute(
                """SELECT COALESCE(sum(total_questions), 0)::int AS n,
                          COALESCE(sum(out_of_context_answers), 0)::int AS s
                     FROM rag_dialogue.v_course_usage WHERE moodle_course_id = %s""",
                (curso_id,))).fetchone()
            citados = await (await con.execute(
                """SELECT document_title AS t, times_cited::int AS n
                     FROM rag_dialogue.v_most_cited_documents
                    WHERE moodle_course_id = %s ORDER BY times_cited DESC LIMIT 3""",
                (curso_id,))).fetchall()
        return UsoCurso(t["n"], t["s"], [(c["t"], c["n"]) for c in citados])

    # ------------------------------------------------------------- dialogo --

    async def _seudonimo(self, con: Any, usuario: str) -> str:
        """HMAC-SHA256: el id de Moodle nunca se guarda."""
        f = await (await con.execute(
            "SELECT rag_security.anonymize_identifier(%s, %s) AS h",
            (usuario, self.a.hmac_salt.get_secret_value()))).fetchone()
        return f["h"]

    async def _mensaje(self, con: Any, conversacion: int, quien: str, texto: str) -> int:
        f = await (await con.execute(
            """INSERT INTO rag_dialogue.messages (conversation_id, sender_type, message_content)
               VALUES (%s, %s, rag_security.encrypt_text(%s, %s)) RETURNING message_id""",
            (conversacion, quien, texto, self.a.crypto_key.get_secret_value()))).fetchone()
        return f["message_id"]

    async def guardar(self, quien: Identidad, pregunta: str, r: Respuesta) -> int:
        async with self._tx(quien.curso_id, escribir=True) as con:
            h = await self._seudonimo(con, quien.usuario)
            # Se reutiliza el hilo de la ultima hora, igual que el plugin. El rol
            # entra en la busqueda para no mezclar sesiones de docente y estudiante.
            f = await (await con.execute(
                """UPDATE rag_dialogue.conversations SET last_activity_at = now()
                    WHERE conversation_id = (
                        SELECT conversation_id FROM rag_dialogue.conversations
                         WHERE user_hash = %s AND moodle_course_id = %s AND user_role = %s
                           AND last_activity_at > now() - interval '1 hour'
                         ORDER BY last_activity_at DESC LIMIT 1)
                RETURNING conversation_id""", (h, quien.curso_id, quien.rol.value))).fetchone()
            if not f:
                f = await (await con.execute(
                    """INSERT INTO rag_dialogue.conversations (user_hash, moodle_course_id, user_role)
                       VALUES (%s, %s, %s) RETURNING conversation_id""",
                    (h, quien.curso_id, quien.rol.value))).fetchone()
            conversacion = f["conversation_id"]
            await self._mensaje(con, conversacion, "user", pregunta)
            mid = await self._mensaje(con, conversacion, "assistant", r.texto)

            lat = r.latencias
            tokens = [None if t is None else min(int(t), 32767)
                      for t in (r.tokens_entrada, r.tokens_salida)]
            await con.execute(
                """INSERT INTO rag_dialogue.assistant_telemetry
                       (message_id, version_id, model_name, latency_ms, embedding_ms, search_ms,
                        llm_ms, input_tokens, output_tokens, is_out_of_context, is_degraded)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, false)""",
                (mid, r.fragmentos[0].version_id if r.fragmentos else None, r.modelo[:50],
                 lat.total, lat.embedding, lat.busqueda, lat.llm, *tokens, r.fuera_de_contexto))

            for i, x in enumerate(r.fragmentos, 1):
                await con.execute(
                    """INSERT INTO rag_dialogue.message_chunks
                           (message_id, chunk_id, similarity_score, rank_position, moodle_course_id,
                            moodle_cmid, module_type, document_title, source_url)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                    (mid, x.chunk_id, x.similitud, i, quien.curso_id, x.cmid, x.tipo[:16],
                     x.titulo[:255], x.url[:512]))
            return mid

    async def valorar(self, quien: Identidad, mensaje_id: int, util: bool, comentario: str) -> bool:
        async with self._tx(quien.curso_id, escribir=True) as con:
            h = await self._seudonimo(con, quien.usuario)
            # Solo inserta si la respuesta pertenece a quien la valora.
            f = await (await con.execute(
                """INSERT INTO rag_dialogue.message_feedback (message_id, is_useful, feedback_comment)
                   SELECT m.message_id, %s, %s
                     FROM rag_dialogue.messages m
                     JOIN rag_dialogue.conversations c ON c.conversation_id = m.conversation_id
                    WHERE m.message_id = %s AND m.sender_type = 'assistant'
                      AND c.user_hash = %s AND c.moodle_course_id = %s
                   ON CONFLICT (message_id) DO UPDATE SET is_useful = EXCLUDED.is_useful,
                       feedback_comment = EXCLUDED.feedback_comment, created_at = now()
                   RETURNING message_id""",
                (util, comentario or None, mensaje_id, h, quien.curso_id))).fetchone()
        return f is not None

    async def trabajo(self, curso_id: int, trabajo_id: int) -> dict[str, Any] | None:
        async with self._tx(curso_id) as con:
            return await (await con.execute(
                """SELECT job_id, job_status, version_id, queued_at, started_at, completed_at
                     FROM rag_knowledge.indexing_jobs
                    WHERE job_id = %s AND moodle_course_id = %s""",
                (trabajo_id, curso_id))).fetchone()
