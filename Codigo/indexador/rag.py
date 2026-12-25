"""
Capa de recuperacion: embeddings con Ollama y lectura de pgvector.

La conexion que usa el servidor MCP se abre con
`default_transaction_read_only = on`. Eso lo decide PostgreSQL, no el codigo:
aunque una herramienta intentara un INSERT, la transaccion lo rechaza.

Ademas cada consulta fija `app.current_course_id`, que es la variable que
leen las politicas de Row Level Security del esquema. Con eso, una pregunta
hecha en el curso A no puede recuperar fragmentos del curso B ni por error de
programacion: el filtro vive en la base.
"""

from __future__ import annotations

import json
from typing import Any

import psycopg2
import psycopg2.extras
import requests

from config import cfg, DIM_EMBED

TIMEOUT_EMBED = 300
TIMEOUT_CHAT = 300


# ------------------------------------------------------------------ Ollama --

def embeddings(textos: list[str]) -> list[list[float]]:
    """
    Vectoriza una lista de textos en UNA sola peticion.

    Ir en lote importa: medido contra metis, una peticion por fragmento paga
    el arranque en frio cada vez (~17 s la primera), mientras que un lote
    amortiza esa carga una sola vez.
    """
    if not textos:
        return []
    c = cfg()
    r = requests.post(
        f"{c.ollama}/api/embed",
        json={"model": c.modelo_embed, "input": textos},
        timeout=TIMEOUT_EMBED,
    )
    r.raise_for_status()
    vectores = r.json().get("embeddings") or []
    if len(vectores) != len(textos):
        raise RuntimeError(
            f"Ollama devolvio {len(vectores)} vectores para {len(textos)} textos."
        )
    for v in vectores:
        if len(v) != DIM_EMBED:
            raise RuntimeError(
                f"El modelo devolvio {len(v)} dimensiones y el esquema espera "
                f"{DIM_EMBED}. Revisa HELIZ_MODELO_EMBED."
            )
    return vectores


def embedding(texto: str) -> list[float]:
    return embeddings([texto])[0]


def generar(prompt: str, temperatura: float = 0.2,
            max_tokens: int = 500) -> str:
    """Genera texto con el modelo de chat. Solo se usa para pruebas manuales."""
    c = cfg()
    r = requests.post(
        f"{c.ollama}/api/generate",
        json={
            "model": c.modelo_chat,
            "prompt": prompt,
            "stream": False,
            "options": {"temperature": temperatura, "num_predict": max_tokens},
        },
        timeout=TIMEOUT_CHAT,
    )
    r.raise_for_status()
    return (r.json().get("response") or "").strip()


def vector_sql(v: list[float]) -> str:
    """pgvector acepta el literal '[1,2,3]'; se castea con ::vector."""
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"


# -------------------------------------------------------------- PostgreSQL --

class PgLectura:
    """Conexion de solo lectura a pgvector. Usar como contexto."""

    def __init__(self) -> None:
        c = cfg()
        self._cn = psycopg2.connect(
            host=c.pg_host, port=c.pg_port, dbname=c.pg_db,
            user=c.pg_lector_user, password=c.pg_lector_pass,
            connect_timeout=10,
            cursor_factory=psycopg2.extras.RealDictCursor,
        )
        # Barrera a nivel de motor: la sesion entera es de solo lectura.
        self._cn.set_session(readonly=True, autocommit=True)

    def __enter__(self) -> "PgLectura":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.cerrar()

    def cerrar(self) -> None:
        try:
            self._cn.close()
        except Exception:
            pass

    def _curso_activo(self, cur, course_id: int | None) -> None:
        """
        Fija la variable que leen las politicas RLS.

        Con None se hace RESET y no se asigna cadena vacia: las politicas
        comparan `moodle_course_id = current_setting(...)::integer`, y una
        cadena vacia no es NULL, asi que no entra por la rama permisiva y
        revienta al convertir ''::integer. RESET la deja de verdad sin fijar,
        que es la unica forma de decir "sin filtro de curso".
        """
        if course_id is None:
            cur.execute("RESET app.current_course_id")
            return
        cur.execute(
            "SELECT set_config('app.current_course_id', %s, false)",
            (str(int(course_id)),),
        )

    # ------------------------------------------------------------ busqueda --

    def buscar(self, course_id: int, vector: list[float], k: int = 5,
               umbral: float = 0.65) -> list[dict[str, Any]]:
        """
        Fragmentos mas cercanos por distancia coseno.

        `umbral` es distancia, no similitud: 0 es identico y 2 es opuesto.
        Por encima del umbral se descarta, para que el asistente pueda decir
        que no tiene informacion en vez de responder con ruido.
        """
        with self._cn.cursor() as cur:
            self._curso_activo(cur, course_id)
            cur.execute(
                """
                SELECT ch.chunk_id,
                       ch.chunk_index,
                       ch.content_chunk,
                       ch.embedding <=> %s::vector AS distancia,
                       d.document_title,
                       d.module_type,
                       d.section_name,
                       d.source_url,
                       d.moodle_cmid
                  FROM rag_knowledge.document_chunks ch
                  JOIN rag_knowledge.course_documents d
                       ON d.document_id = ch.document_id
                  JOIN rag_knowledge.index_versions v
                       ON v.version_id = d.version_id
                 WHERE ch.moodle_course_id = %s
                   AND v.index_status = 'active'
                 ORDER BY ch.embedding <=> %s::vector
                 LIMIT %s
                """,
                (vector_sql(vector), course_id, vector_sql(vector), k),
            )
            filas = [dict(f) for f in cur.fetchall()]

        for f in filas:
            f["distancia"] = round(float(f["distancia"]), 4)
            f["similitud"] = round(1.0 - float(f["distancia"]), 4)
        return [f for f in filas if f["distancia"] <= umbral]

    # ---------------------------------------------------------- cronologia --

    def cronologia(self, course_id: int) -> list[dict[str, Any]]:
        with self._cn.cursor() as cur:
            self._curso_activo(cur, course_id)
            cur.execute(
                """
                SELECT a.moodle_cmid, a.module_type, a.activity_title,
                       a.section_name, a.source_url, a.is_visible,
                       s.open_date, s.due_date, s.cutoff_date, s.grading_due_date
                  FROM rag_chronology.course_activities a
                  LEFT JOIN rag_chronology.activity_schedules s
                       ON s.activity_id = a.activity_id
                 WHERE a.moodle_course_id = %s
                 ORDER BY s.due_date NULLS LAST, a.moodle_cmid
                """,
                (course_id,),
            )
            return [dict(f) for f in cur.fetchall()]

    # -------------------------------------------------------------- estado --

    def estado_indice(self, course_id: int) -> dict[str, Any]:
        with self._cn.cursor() as cur:
            self._curso_activo(cur, course_id)
            cur.execute(
                """
                SELECT v.version_id, v.version_number, v.index_status,
                       v.created_at, v.activated_at,
                       COUNT(DISTINCT d.document_id) AS documentos,
                       COUNT(ch.chunk_id)            AS fragmentos
                  FROM rag_knowledge.index_versions v
                  LEFT JOIN rag_knowledge.course_documents d
                       ON d.version_id = v.version_id
                  LEFT JOIN rag_knowledge.document_chunks ch
                       ON ch.document_id = d.document_id
                 WHERE v.moodle_course_id = %s
                 GROUP BY v.version_id
                 ORDER BY v.version_number DESC
                """,
                (course_id,),
            )
            versiones = [dict(f) for f in cur.fetchall()]

        activa = next((v for v in versiones if v["index_status"] == "active"), None)
        return {
            "moodle_course_id": course_id,
            "version_activa": activa,
            "versiones": versiones,
            "indexado": activa is not None and (activa["fragmentos"] or 0) > 0,
        }

    def documentos_indexados(self, course_id: int) -> list[dict[str, Any]]:
        with self._cn.cursor() as cur:
            self._curso_activo(cur, course_id)
            cur.execute(
                """
                SELECT d.moodle_cmid, d.module_type, d.document_title,
                       d.section_name, d.indexed_at,
                       COUNT(ch.chunk_id) AS fragmentos
                  FROM rag_knowledge.course_documents d
                  JOIN rag_knowledge.index_versions v
                       ON v.version_id = d.version_id
                  LEFT JOIN rag_knowledge.document_chunks ch
                       ON ch.document_id = d.document_id
                 WHERE d.moodle_course_id = %s
                   AND v.index_status = 'active'
                 GROUP BY d.document_id
                 ORDER BY d.section_name, d.document_title
                """,
                (course_id,),
            )
            return [dict(f) for f in cur.fetchall()]


def json_seguro(obj: Any) -> str:
    """Serializa a JSON convirtiendo fechas y decimales a texto."""
    return json.dumps(obj, ensure_ascii=False, indent=2, default=str)
