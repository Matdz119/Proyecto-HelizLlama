#!/usr/bin/env python3
"""
Indexador de HelizLlama: lee Moodle y llena pgvector.

Es la UNICA pieza que escribe, y escribe solo en PostgreSQL. Usa el rol
`heliz_ingestor_svc`, distinto del que usa el servidor MCP. Hacia Moodle va
por la conexion de solo lectura, igual que todo lo demas.

Indexa en sombra: crea una version nueva con estado 'shadow', la llena, y
solo al terminar bien la activa y archiva la anterior. Si falla a medias, el
indice que esta sirviendo las consultas sigue intacto.

Uso:
    python3 indexador.py --listar
    python3 indexador.py --curso BDA-2026
    python3 indexador.py --todos
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from datetime import datetime, timezone

import psycopg2
import psycopg2.extras

import rag
from config import CHUNK_CHARS, CHUNK_SOLAPE, cfg
from moodle_ro import MoodleLectura

# Cuantos fragmentos se vectorizan por peticion a Ollama.
LOTE_EMBED = 16

# Longitudes de las columnas que recortamos antes de insertar, para que un
# dato largo no tumbe el indexado entero con un error de la base.
LARGO_ERROR = 500    # indexing_jobs.error_message
LARGO_MIME = 80      # activity_attachments.mime_type
LARGO_NOMBRE = 255   # activity_attachments.file_name


def sha256(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def fragmentar(texto: str, tam: int = CHUNK_CHARS,
               solape: int = CHUNK_SOLAPE) -> list[str]:
    """
    Corta el texto en fragmentos con solapamiento, respetando los parrafos
    cuando se puede.

    El solapamiento no es decorativo: sin el, una frase que cae justo en el
    corte queda partida entre dos fragmentos y puede no recuperarse ninguno
    de los dos.
    """
    texto = texto.strip()
    if not texto:
        return []
    if len(texto) <= tam:
        return [texto]

    parrafos = [p.strip() for p in texto.split("\n\n") if p.strip()]
    fragmentos: list[str] = []
    actual = ""

    for parr in parrafos:
        # Un parrafo mas largo que el fragmento se corta por caracteres.
        if len(parr) > tam:
            if actual:
                fragmentos.append(actual)
                actual = ""
            paso = tam - solape
            for i in range(0, len(parr), paso):
                trozo = parr[i:i + tam].strip()
                if trozo:
                    fragmentos.append(trozo)
            continue

        if len(actual) + len(parr) + 2 <= tam:
            actual = f"{actual}\n\n{parr}" if actual else parr
        else:
            fragmentos.append(actual)
            # Arrastra la cola del fragmento anterior como solapamiento.
            cola = actual[-solape:] if solape else ""
            actual = f"{cola}\n\n{parr}".strip() if cola else parr

    if actual:
        fragmentos.append(actual)
    return fragmentos


def ts(epoch: int | None):
    """Epoch de Moodle a datetime con zona. Moodle usa 0 como 'sin fecha'."""
    if not epoch:
        return None
    return datetime.fromtimestamp(int(epoch), tz=timezone.utc)


class Indexador:
    def __init__(self) -> None:
        c = cfg()
        self.cfg = c
        self.pg = psycopg2.connect(
            host=c.pg_host, port=c.pg_port, dbname=c.pg_db,
            user=c.pg_escritor_user, password=c.pg_escritor_pass,
            connect_timeout=10,
            cursor_factory=psycopg2.extras.RealDictCursor,
        )
        self.pg.autocommit = False

    def cerrar(self) -> None:
        try:
            self.pg.close()
        except Exception:
            pass

    def _rls(self, cur, course_id: int) -> None:
        """Las politicas RLS exigen esta variable tambien para escribir."""
        cur.execute(
            "SELECT set_config('app.current_course_id', %s, false)",
            (str(course_id),),
        )

    def url_modulo(self, module_type: str, cmid: int) -> str:
        return f"{self.cfg.wwwroot}/mod/{module_type}/view.php?id={cmid}"

    # -------------------------------------------------------- cola de trabajos --

    def abrir_trabajo(self, course_id: int) -> int:
        """
        Registra el intento de indexado y lo deja en 'processing'.

        Se confirma de inmediato, en su propia transaccion, y a proposito: si
        el indexado falla y hay que deshacer, la fila del trabajo tiene que
        sobrevivir al rollback. Un registro de intentos que desaparece cuando
        el intento fracasa no sirve para nada.

        Los estados validos son pending/processing/completed/failed.
        """
        with self.pg.cursor() as cur:
            self._rls(cur, course_id)
            cur.execute(
                """INSERT INTO rag_knowledge.indexing_jobs
                       (moodle_course_id, job_status, attempt_count, started_at)
                   VALUES (%s, 'processing', 1, now())
                   RETURNING job_id""",
                (course_id,),
            )
            job_id = cur.fetchone()["job_id"]
        self.pg.commit()
        return job_id

    def cerrar_trabajo(self, course_id: int, job_id: int, estado: str,
                       version_id: int | None = None,
                       error: str | None = None) -> None:
        try:
            if estado == "failed":
                # La transaccion viene abortada por el error original.
                self.pg.rollback()
            with self.pg.cursor() as cur:
                self._rls(cur, course_id)
                cur.execute(
                    """UPDATE rag_knowledge.indexing_jobs
                          SET job_status   = %s,
                              version_id   = COALESCE(%s, version_id),
                              error_message = %s,
                              completed_at = now()
                        WHERE job_id = %s""",
                    (estado, version_id, error[:LARGO_ERROR] if error else None, job_id),
                )
            self.pg.commit()
        except Exception:
            pass

    # ----------------------------------------------------------- cronologia --

    def sincronizar_cronologia(self, course_id: int, docs: list[dict]) -> int:
        """
        Refleja las actividades y sus fechas. Es un UPSERT, no un borrado y
        recreado, para no perder las filas 1:1 que cuelgan de activity_id.
        """
        n = 0
        with self.pg.cursor() as cur:
            self._rls(cur, course_id)
            for d in docs:
                # El esquema no admite 'quiz' en knowledge pero si en chronology.
                cur.execute(
                    """
                    INSERT INTO rag_chronology.course_activities
                        (moodle_course_id, moodle_cmid, module_type,
                         activity_title, section_name, source_url, is_visible,
                         created_in_moodle_at, modified_in_moodle_at, synced_at)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, now())
                    ON CONFLICT (moodle_course_id, moodle_cmid) DO UPDATE SET
                        activity_title        = EXCLUDED.activity_title,
                        section_name          = EXCLUDED.section_name,
                        source_url            = EXCLUDED.source_url,
                        is_visible            = EXCLUDED.is_visible,
                        modified_in_moodle_at = EXCLUDED.modified_in_moodle_at,
                        synced_at             = now()
                    RETURNING activity_id
                    """,
                    (
                        course_id, d["cmid"], d["module_type"],
                        d["titulo"], d["section_name"],
                        self.url_modulo(d["module_type"], d["cmid"]),
                        d["visible"],
                        ts(d["added"]) or datetime.now(timezone.utc),
                        # Fecha real de edicion, no la de creacion repetida:
                        # es la que permite saber que cambio desde la ultima
                        # sincronizacion. Ver moodle_ro.fecha_modificacion().
                        ts(d.get("modificado") or d["added"])
                        or datetime.now(timezone.utc),
                    ),
                )
                activity_id = cur.fetchone()["activity_id"]
                n += 1

                # La tabla de fechas es 1:1 y solo para lo que tiene fechas.
                if d["fechas"]:
                    cur.execute(
                        """
                        INSERT INTO rag_chronology.activity_schedules
                            (activity_id, open_date, due_date, cutoff_date,
                             grading_due_date)
                        VALUES (%s, %s, %s, %s, %s)
                        ON CONFLICT (activity_id) DO UPDATE SET
                            open_date        = EXCLUDED.open_date,
                            due_date         = EXCLUDED.due_date,
                            cutoff_date      = EXCLUDED.cutoff_date,
                            grading_due_date = EXCLUDED.grading_due_date
                        """,
                        (
                            activity_id,
                            ts(d["fechas"].get("open_date")),
                            ts(d["fechas"].get("due_date")),
                            ts(d["fechas"].get("cutoff_date")),
                            ts(d["fechas"].get("grading_due_date")),
                        ),
                    )

                # Regla 6: conteos agregados para el docente. Solo las
                # tareas los traen; el resto deja el dict vacio.
                if d.get("entregas"):
                    e = d["entregas"]
                    cur.execute(
                        """
                        INSERT INTO rag_chronology.activity_submission_stats
                            (activity_id, enrolled_students_count,
                             submitted_count, draft_count,
                             last_submission_at, updated_at)
                        VALUES (%s, %s, %s, %s, %s, now())
                        ON CONFLICT (activity_id) DO UPDATE SET
                            enrolled_students_count =
                                EXCLUDED.enrolled_students_count,
                            submitted_count   = EXCLUDED.submitted_count,
                            draft_count       = EXCLUDED.draft_count,
                            last_submission_at = EXCLUDED.last_submission_at,
                            updated_at        = now()
                        """,
                        (
                            activity_id,
                            e.get("enrolled_students_count") or 0,
                            e.get("submitted_count") or 0,
                            e.get("draft_count") or 0,
                            ts(e.get("last_submission_at")),
                        ),
                    )

                self._sincronizar_adjuntos(cur, activity_id, d.get("adjuntos") or [])
        return n

    def _sincronizar_adjuntos(self, cur, activity_id: int,
                              adjuntos: list[dict]) -> None:
        """
        Refleja el inventario de ficheros de una actividad.

        Primero inserta o actualiza, y despues borra lo que ya no esta: si se
        hiciera al contrario, un fichero que no ha cambiado se borraria y se
        volveria a crear en cada pasada, y attachment_id -del que no cuelga
        nada hoy, pero que es una PK- cambiaria sin motivo.

        La clave natural es el hash del contenido, no el nombre: renombrar un
        fichero en Moodle no lo convierte en otro fichero, y dos nombres con
        el mismo contenido son la misma subida.
        """
        hashes = []
        for a in adjuntos:
            h = a.get("contenthash")
            if not h:
                continue
            hashes.append(h)
            subido = ts(a.get("timecreated")) or datetime.now(timezone.utc)
            cur.execute(
                """
                INSERT INTO rag_chronology.activity_attachments
                    (activity_id, file_hash, file_name, mime_type,
                     file_size_bytes, uploaded_at, modified_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (activity_id, file_hash) DO UPDATE SET
                    file_name       = EXCLUDED.file_name,
                    mime_type       = EXCLUDED.mime_type,
                    file_size_bytes = EXCLUDED.file_size_bytes,
                    modified_at     = EXCLUDED.modified_at
                """,
                (
                    activity_id, h,
                    (a.get("filename") or "sin-nombre")[:LARGO_NOMBRE],
                    # mimetype viene NULL en Moodle para algunos ficheros y la
                    # columna es NOT NULL.
                    (a.get("mimetype") or "application/octet-stream")[:LARGO_MIME],
                    int(a.get("filesize") or 0),
                    subido,
                    ts(a.get("timemodified")) or subido,
                ),
            )

        if hashes:
            cur.execute(
                """DELETE FROM rag_chronology.activity_attachments
                    WHERE activity_id = %s AND file_hash <> ALL(%s)""",
                (activity_id, hashes),
            )
        else:
            cur.execute(
                """DELETE FROM rag_chronology.activity_attachments
                    WHERE activity_id = %s""",
                (activity_id,),
            )

    # -------------------------------------------------------- indice en sombra --

    def crear_version_sombra(self, course_id: int) -> tuple[int, int]:
        with self.pg.cursor() as cur:
            self._rls(cur, course_id)
            cur.execute(
                """SELECT COALESCE(MAX(version_number), 0) + 1 AS siguiente
                     FROM rag_knowledge.index_versions
                    WHERE moodle_course_id = %s""",
                (course_id,),
            )
            num = cur.fetchone()["siguiente"]
            cur.execute(
                """INSERT INTO rag_knowledge.index_versions
                       (moodle_course_id, version_number, index_status)
                   VALUES (%s, %s, 'shadow')
                   RETURNING version_id""",
                (course_id, num),
            )
            version_id = cur.fetchone()["version_id"]

        # Se confirma ya, en su propia transaccion. Sin esto, cuando el
        # indexado falla el rollback de marcar_fallida() se lleva por delante
        # la propia fila que iba a marcar, su UPDATE no afecta a nadie y el
        # estado 'failed' resulta inalcanzable: un intento fallido no dejaba
        # ningun rastro. La version queda en 'shadow', que es invisible para
        # la recuperacion, asi que confirmarla no expone nada a medio hacer.
        self.pg.commit()
        return version_id, num

    def activar_version(self, course_id: int, version_id: int) -> None:
        with self.pg.cursor() as cur:
            self._rls(cur, course_id)
            cur.execute(
                """UPDATE rag_knowledge.index_versions
                      SET index_status = 'archived'
                    WHERE moodle_course_id = %s
                      AND index_status = 'active'
                      AND version_id <> %s""",
                (course_id, version_id),
            )
            cur.execute(
                """UPDATE rag_knowledge.index_versions
                      SET index_status = 'active', activated_at = now()
                    WHERE version_id = %s""",
                (version_id,),
            )

    def retirar_borradas(self, course_id: int, cmids: list[int]) -> int:
        """
        Quita de la cronologia lo que ya no existe en Moodle, para que no siga
        apareciendo en el calendario. Las citas de respuestas antiguas llevan
        su propia copia del titulo y del enlace, asi que no se pierden.
        """
        with self.pg.cursor() as cur:
            self._rls(cur, course_id)
            for tabla in ("rag_knowledge.course_documents",
                          "rag_chronology.course_activities"):
                cur.execute(
                    f"""DELETE FROM {tabla}
                         WHERE moodle_course_id = %s
                           AND NOT (moodle_cmid = ANY(%s))""",
                    (course_id, cmids))
            return cur.rowcount

    def ultimo_fallo(self, course_id: int, trabajo_actual: int) -> bool:
        """
        ¿Fallo el intento anterior? La cronologia se guarda antes de
        vectorizar, asi que tras un fallo las fechas ya coinciden y el curso
        pareceria al dia sin estarlo.
        """
        with self.pg.cursor() as cur:
            self._rls(cur, course_id)
            cur.execute(
                """SELECT job_status FROM rag_knowledge.indexing_jobs
                    WHERE moodle_course_id = %s AND job_id < %s
                    ORDER BY job_id DESC LIMIT 1""",
                (course_id, trabajo_actual))
            f = cur.fetchone()
            return bool(f) and f["job_status"] == "failed"

    def actualizar_curso(self, moodle: MoodleLectura, course_id: int) -> bool:
        """
        Indexa solo si algo cambio. Si no, refresca fechas, visibilidad y
        conteos de entregas, que no necesitan el modelo. Devuelve si indexo.
        """
        job_id = self.abrir_trabajo(course_id)
        if (self.ultimo_fallo(course_id, job_id)
                or self.diagnostico_cambios(moodle, course_id)["cambiado"]):
            self.indexar_curso(moodle, course_id)
            return True
        self.sincronizar_cronologia(course_id, moodle.documentos(course_id))
        self.pg.commit()
        self.cerrar_trabajo(course_id, job_id, "completed")
        return False

    def marcar_fallida(self, course_id: int, version_id: int) -> None:
        """
        Marca la version en sombra como fallida tras un error.

        Lleva course_id porque index_versions tiene RLS: sin fijar la variable
        el UPDATE no afecta a ninguna fila y la version se quedaria en
        'shadow' para siempre, sin que nada avisara. El rollback previo es
        imprescindible: la transaccion viene abortada por el error original y
        PostgreSQL rechaza cualquier sentencia hasta deshacerla.
        """
        try:
            self.pg.rollback()
            with self.pg.cursor() as cur:
                self._rls(cur, course_id)
                cur.execute(
                    """UPDATE rag_knowledge.index_versions
                          SET index_status = 'failed' WHERE version_id = %s""",
                    (version_id,),
                )
            self.pg.commit()
        except Exception:
            pass

    def purgar_versiones_viejas(self, course_id: int, conservar: int = 2) -> int:
        """Borra las versiones archivadas mas alla de las N ultimas."""
        with self.pg.cursor() as cur:
            self._rls(cur, course_id)
            cur.execute(
                """DELETE FROM rag_knowledge.index_versions
                    WHERE version_id IN (
                        SELECT version_id FROM rag_knowledge.index_versions
                         WHERE moodle_course_id = %s AND index_status = 'archived'
                         ORDER BY version_number DESC
                         OFFSET %s
                    )""",
                (course_id, conservar),
            )
            return cur.rowcount

    def documentos_de_la_activa(self, course_id: int) -> dict[int, dict]:
        """
        Documentos de la version activa, indexados por cmid.

        Sirve para no volver a vectorizar lo que no ha cambiado. Se consulta
        ANTES de activar la version en sombra, asi que 'active' sigue siendo
        la anterior.
        """
        with self.pg.cursor() as cur:
            self._rls(cur, course_id)
            cur.execute(
                """SELECT d.moodle_cmid, d.document_id, d.content_hash
                     FROM rag_knowledge.course_documents d
                     JOIN rag_knowledge.index_versions v
                          ON v.version_id = d.version_id
                    WHERE d.moodle_course_id = %s
                      AND v.index_status = 'active'""",
                (course_id,),
            )
            return {f["moodle_cmid"]: dict(f) for f in cur.fetchall()}

    def copiar_fragmentos(self, cur, origen_id: int, destino_id: int) -> int:
        """
        Copia los fragmentos de un documento a otro, embeddings incluidos.

        Es la optimizacion que hace barato reindexar: vectorizar es lo unico
        caro del proceso -y lo unico que necesita que Ollama este encendido-,
        asi que un documento cuyo texto no ha cambiado se copia con un solo
        INSERT ... SELECT dentro de PostgreSQL, sin salir a la red.

        Ojo: presupone que los fragmentos de origen se trocearon con los
        mismos CHUNK_CHARS / CHUNK_SOLAPE que usariamos ahora. Si se cambia
        esa configuracion hay que forzar un reindexado completo con --rehacer,
        porque si no quedarian mezclados trozos de dos tamanos distintos.
        """
        cur.execute(
            """INSERT INTO rag_knowledge.document_chunks
                   (document_id, moodle_course_id, chunk_index,
                    content_chunk, chunk_hash, embedding)
               SELECT %s, moodle_course_id, chunk_index,
                      content_chunk, chunk_hash, embedding
                 FROM rag_knowledge.document_chunks
                WHERE document_id = %s""",
            (destino_id, origen_id),
        )
        return cur.rowcount

    def estado_sincronizado(self, course_id: int) -> dict[int, int]:
        """{cmid: epoch} de lo que tenemos registrado en la cronologia."""
        with self.pg.cursor() as cur:
            self._rls(cur, course_id)
            cur.execute(
                """SELECT moodle_cmid, modified_in_moodle_at
                     FROM rag_chronology.course_activities
                    WHERE moodle_course_id = %s""",
                (course_id,),
            )
            return {f["moodle_cmid"]: int(f["modified_in_moodle_at"].timestamp())
                    for f in cur.fetchall()}

    def tiene_indice_activo(self, course_id: int) -> bool:
        with self.pg.cursor() as cur:
            self._rls(cur, course_id)
            cur.execute(
                """SELECT 1 FROM rag_knowledge.index_versions
                    WHERE moodle_course_id = %s AND index_status = 'active'
                    LIMIT 1""",
                (course_id,),
            )
            return cur.fetchone() is not None

    def diagnostico_cambios(self, moodle: MoodleLectura,
                            course_id: int) -> dict:
        """
        Compara Moodle con lo indexado y dice que ha cambiado.

        Detecta las tres formas en que un curso puede quedar desfasado:
        actividades nuevas, actividades borradas y actividades editadas. Un
        curso sin indice activo cuenta siempre como pendiente, aunque las
        fechas cuadren, porque la cronologia puede estar al dia mientras el
        indice no existe -justo lo que pasa cuando un indexado fallo a mitad.
        """
        actual = moodle.resumen_modificacion(course_id)
        guardado = self.estado_sincronizado(course_id)

        nuevas = sorted(set(actual) - set(guardado))
        borradas = sorted(set(guardado) - set(actual))
        editadas = sorted(c for c in set(actual) & set(guardado)
                          if actual[c] != guardado[c])
        sin_indice = not self.tiene_indice_activo(course_id)

        return {
            "course_id": course_id,
            "nuevas": nuevas,
            "borradas": borradas,
            "editadas": editadas,
            "sin_indice": sin_indice,
            "cambiado": bool(nuevas or borradas or editadas or sin_indice),
        }

    # ------------------------------------------------------------- indexado --

    def indexar_curso(self, moodle: MoodleLectura, course_id: int,
                      rehacer: bool = False) -> dict:
        """
        Reconstruye el indice del curso en una version en sombra.

        Con `rehacer` se ignoran los embeddings ya calculados y se vectoriza
        todo otra vez. Hace falta cuando cambia el modelo de embeddings o el
        tamano de los fragmentos, porque en esos casos lo guardado deja de ser
        comparable con lo nuevo.
        """
        curso = moodle.curso(course_id)
        if not curso:
            raise ValueError(f"No existe el curso {course_id}")

        print(f"\n=== {curso['shortname']} - {curso['fullname']} (id {course_id}) ===")

        # El trabajo se abre antes de leer nada: si el fallo ocurre leyendo
        # Moodle, tambien queremos que quede constancia del intento.
        job_id = self.abrir_trabajo(course_id)
        print(f"  trabajo #{job_id} en curso")

        try:
            docs = moodle.documentos(course_id)
        except Exception as e:
            self.cerrar_trabajo(course_id, job_id, "failed", error=str(e))
            raise
        print(f"  actividades leidas: {len(docs)}")

        avisos = [a for d in docs for a in d["avisos"]]
        for a in avisos:
            print(f"  ! {a}")

        try:
            n_act = self.sincronizar_cronologia(course_id, docs)
            self.pg.commit()
        except Exception as e:
            self.cerrar_trabajo(course_id, job_id, "failed", error=str(e))
            raise
        print(f"  cronologia sincronizada: {n_act} actividades")

        # Solo los tipos con texto aprovechable. La lista es mas corta que el
        # CHECK de la tabla a proposito: 'quiz' solo aportaria su enunciado y
        # ensuciaria la recuperacion con texto que no responde nada.
        tipos_ok = {"assign", "resource", "page", "forum", "wiki", "url",
                    "folder", "label", "book"}
        con_texto = [d for d in docs
                     if d["texto"].strip() and d["module_type"] in tipos_ok]
        print(f"  con texto indexable: {len(con_texto)}")

        # Lo que ya hay indexado, para reutilizar sus embeddings. Se lee antes
        # de crear la sombra, mientras 'active' sigue siendo la version vieja.
        previos = {} if rehacer else self.documentos_de_la_activa(course_id)
        if previos:
            print(f"  version activa previa: {len(previos)} documentos reutilizables")
        elif rehacer:
            print("  --rehacer: se vectoriza todo de nuevo")

        version_id, num = self.crear_version_sombra(course_id)
        print(f"  version en sombra: v{num} (id {version_id})")

        total_frag = 0
        n_reusados = 0
        n_vectorizados = 0
        try:
            with self.pg.cursor() as cur:
                self._rls(cur, course_id)

                for d in con_texto:
                    fragmentos = fragmentar(d["texto"])
                    if not fragmentos:
                        continue

                    hash_actual = sha256(d["texto"])
                    anterior = previos.get(d["cmid"])
                    reutilizable = (anterior is not None
                                    and anterior["content_hash"] == hash_actual)

                    cur.execute(
                        """INSERT INTO rag_knowledge.course_documents
                               (version_id, moodle_course_id, moodle_cmid,
                                module_type, document_title, section_name,
                                source_url, content_hash,
                                page_count, is_truncated)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                           RETURNING document_id""",
                        (
                            version_id, course_id, d["cmid"], d["module_type"],
                            d["titulo"], d["section_name"],
                            self.url_modulo(d["module_type"], d["cmid"]),
                            hash_actual,
                            # NULL, no 0: una etiqueta no tiene "cero paginas",
                            # es que el concepto no le aplica.
                            d.get("paginas") or None,
                            bool(d.get("truncado")),
                        ),
                    )
                    document_id = cur.fetchone()["document_id"]

                    if reutilizable:
                        # El texto es identico al ya indexado: se copian sus
                        # vectores y no se llama a Ollama.
                        copiados = self.copiar_fragmentos(
                            cur, anterior["document_id"], document_id)
                        total_frag += copiados
                        n_reusados += 1
                        print(f"    = {d['titulo'][:56]:<56} {copiados:>3} frag. "
                              f"(reutilizados)")
                        continue

                    # Vectorizar por lotes y no uno a uno.
                    for inicio in range(0, len(fragmentos), LOTE_EMBED):
                        lote = fragmentos[inicio:inicio + LOTE_EMBED]
                        vectores = rag.embeddings(lote)
                        psycopg2.extras.execute_batch(
                            cur,
                            """INSERT INTO rag_knowledge.document_chunks
                                   (document_id, moodle_course_id, chunk_index,
                                    content_chunk, chunk_hash, embedding)
                               VALUES (%s, %s, %s, %s, %s, %s::vector)""",
                            [
                                (
                                    document_id, course_id, inicio + j,
                                    txt, sha256(txt), rag.vector_sql(vec),
                                )
                                for j, (txt, vec) in enumerate(zip(lote, vectores))
                            ],
                        )
                        total_frag += len(lote)

                    n_vectorizados += 1
                    print(f"    + {d['titulo'][:56]:<56} {len(fragmentos):>3} frag.")

            self.activar_version(course_id, version_id)
            borradas = self.retirar_borradas(course_id, [d["cmid"] for d in docs])
            self.pg.commit()
            if borradas:
                print(f"  actividades retiradas: {borradas}")
            purgadas = self.purgar_versiones_viejas(course_id)
            self.pg.commit()

            print(f"  version v{num} ACTIVA: "
                  f"{len(con_texto)} documentos, {total_frag} fragmentos "
                  f"({n_vectorizados} vectorizados, {n_reusados} reutilizados)")
            if purgadas:
                print(f"  versiones antiguas purgadas: {purgadas}")

            self.cerrar_trabajo(course_id, job_id, "completed",
                                version_id=version_id)

            return {
                "curso": curso["shortname"],
                "course_id": course_id,
                "version": num,
                "documentos": len(con_texto),
                "fragmentos": total_frag,
                "vectorizados": n_vectorizados,
                "reutilizados": n_reusados,
                "actividades": n_act,
                "avisos": avisos,
            }

        except Exception as e:
            print(f"  FALLO: {e}", file=sys.stderr)
            # Primero el trabajo, que deshace la transaccion abortada, y
            # despues la version: al revez, marcar_fallida() haria el rollback
            # y cerrar_trabajo() encontraria la conexion ya limpia pero
            # habriamos perdido el orden de los dos commits.
            self.cerrar_trabajo(course_id, job_id, "failed",
                                version_id=version_id, error=str(e))
            self.marcar_fallida(course_id, version_id)
            print("  la version anterior sigue activa e intacta", file=sys.stderr)
            raise


def main() -> int:
    ap = argparse.ArgumentParser(description="Indexador RAG de HelizLlama")
    ap.add_argument("--curso", action="append", default=[],
                    help="id o shortname; se puede repetir")
    ap.add_argument("--todos", action="store_true", help="indexa todos los cursos")
    ap.add_argument("--listar", action="store_true", help="solo lista los cursos")
    ap.add_argument("--cambios", action="store_true",
                    help="de los cursos elegidos, indexa solo los que cambiaron")
    ap.add_argument("--revisar", action="store_true",
                    help="dice que cambio en cada curso y no indexa nada")
    ap.add_argument("--rehacer", action="store_true",
                    help="vectoriza todo de nuevo, sin reutilizar embeddings")
    args = ap.parse_args()

    with MoodleLectura() as moodle:
        if args.listar:
            print(f"{'id':>4}  {'shortname':<14} fullname")
            print("-" * 60)
            for c in moodle.cursos():
                print(f"{c['id']:>4}  {c['shortname']:<14} {c['fullname']}")
            return 0

        # --revisar y --cambios sin seleccion miran todo el sitio: preguntar
        # "que ha cambiado" solo tiene sentido sobre el conjunto entero.
        if args.todos or ((args.revisar or args.cambios) and not args.curso):
            objetivos = [c["id"] for c in moodle.cursos()]
        elif args.curso:
            objetivos = []
            for ref in args.curso:
                cid = moodle.resolver_curso(ref)
                if cid is None:
                    print(f"No encuentro el curso '{ref}'", file=sys.stderr)
                    return 1
                objetivos.append(cid)
        else:
            ap.print_help()
            return 1

        idx = Indexador()
        try:
            if args.revisar or args.cambios:
                informes = [idx.diagnostico_cambios(moodle, cid)
                            for cid in objetivos]
                print(f"\n{'curso':>5}  {'nuevas':>6} {'editadas':>8} "
                      f"{'borradas':>8}  estado")
                print("-" * 52)
                for inf in informes:
                    if inf["sin_indice"]:
                        estado = "SIN INDICE"
                    elif inf["cambiado"]:
                        estado = "pendiente"
                    else:
                        estado = "al dia"
                    print(f"{inf['course_id']:>5}  {len(inf['nuevas']):>6} "
                          f"{len(inf['editadas']):>8} {len(inf['borradas']):>8}"
                          f"  {estado}")

                if args.revisar:
                    return 0

                objetivos = [i["course_id"] for i in informes if i["cambiado"]]
                if not objetivos:
                    print("\nNada que reindexar: todo al dia.")
                    return 0
                print(f"\nA reindexar: {len(objetivos)} curso(s)")

            resultados = [idx.indexar_curso(moodle, cid, rehacer=args.rehacer)
                          for cid in objetivos]
        finally:
            idx.cerrar()

    print("\n=== Resumen ===")
    for r in resultados:
        print(f"  {r['curso']:<12} v{r['version']}  "
              f"{r['documentos']:>2} docs  {r['fragmentos']:>3} frag.  "
              f"{r['actividades']:>2} act.  "
              f"({r['vectorizados']} vectorizados, {r['reutilizados']} reutilizados)")
    pendientes = [a for r in resultados for a in r["avisos"]]
    if pendientes:
        print(f"\n  {len(pendientes)} aviso(s) de extraccion sin resolver:")
        for a in dict.fromkeys(pendientes):
            print(f"    - {a}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
