"""
Acceso de SOLO LECTURA a la base de datos de Moodle (MariaDB).

Tres capas independientes impiden escribir, de forma que ninguna depende de
que el codigo de arriba se porte bien:

  1. El usuario de MariaDB solo tiene GRANT SELECT, y solo en una lista de
     tablas (ver crear_lector_moodle.sh). No hay privilegio que ejercer.
  2. Cada conexion arranca con SET SESSION TRANSACTION READ ONLY.
  3. _consultar() rechaza cualquier sentencia que no empiece por SELECT.

La capa 1 es la que de verdad manda; las otras dos existen para que un error
de programacion falle aqui, ruidosamente, y no en la base de datos de Moodle.
"""

from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any

import pymysql

# pypdf es opcional a proposito: si no esta instalado, los PDF se siguen
# saltando con su aviso de siempre y el indexado no se rompe. El resto del
# corpus (page, label, forum, .txt, .md, .html) se indexa igual.
try:
    from pypdf import PdfReader
except ImportError:
    PdfReader = None

from config import cfg
from docx_texto import extraer as extraer_docx

# Nivel de contexto de un modulo de curso en Moodle (CONTEXT_MODULE).
CONTEXT_MODULE = 70

# Regla 5: cuantas paginas de un PDF se indexan. Lo que pase de aqui NO se
# vectoriza, asi que el asistente no puede citarlo ni aunque el prompt se
# equivoque: la garantia la impone este numero, no la obediencia del modelo.
# Las paginas totales si se guardan, para poder avisar de lo que queda fuera.
PDF_PAGINAS_MAX = 4

# Modulos de los que sabemos extraer texto. El resto se ignora.
MODULOS_SOPORTADOS = (
    "page", "assign", "resource", "forum", "url", "label", "book", "quiz",
    "folder",
)

# Contenido hijo que tambien se indexa, para calcular la fecha real de
# modificacion. Un foro no toca su propio timemodified cuando alguien escribe
# un mensaje, pero el mensaje si se indexa: a efectos del indice, ha cambiado.
#
# Cada consulta recibe el id de la INSTANCIA del modulo y devuelve `ultima`.
# Van escritas una a una y no con un esquema generico porque no comparten
# forma: forum_posts cuelga de forum_discussions, no del foro, asi que
# necesita un JOIN que book_chapters no necesita.
SQL_FECHA_HIJAS = {
    "forum": """SELECT MAX(p.modified) AS ultima
                  FROM {p}forum_posts p
                  JOIN {p}forum_discussions d ON d.id = p.discussion
                 WHERE d.forum = %s""",
    "book": """SELECT MAX(timemodified) AS ultima
                 FROM {p}book_chapters WHERE bookid = %s""",
}


def html_a_texto(bruto: str | None) -> str:
    """Convierte el HTML de Moodle en texto plano legible para el modelo."""
    if not bruto:
        return ""
    txt = bruto
    # Las celdas y saltos deben separar palabras, no pegarlas.
    txt = re.sub(r"(?i)<\s*(br|/p|/div|/h[1-6]|/li|/tr)\s*/?\s*>", "\n", txt)
    txt = re.sub(r"(?i)<\s*(/td|/th)\s*>", " | ", txt)
    txt = re.sub(r"(?is)<\s*(script|style).*?>.*?<\s*/\s*\1\s*>", " ", txt)
    txt = re.sub(r"<[^>]+>", " ", txt)
    txt = html.unescape(txt)
    txt = re.sub(r"[ \t\xa0]+", " ", txt)
    txt = re.sub(r"\n\s*\n\s*\n+", "\n\n", txt)
    return txt.strip()


class MoodleLectura:
    """Conexion de solo lectura a Moodle. Usar como contexto."""

    def __init__(self) -> None:
        c = cfg()
        self.p = c.my_prefix
        self.moodledata = Path(c.moodledata)
        # Con vistas, los conteos llegan ya agregados y no se leen tablas.
        self.con_vistas = c.moodle_vistas
        self._cn = pymysql.connect(
            host=c.my_host,
            port=c.my_port,
            user=c.my_user,
            password=c.my_pass,
            database=c.my_db,
            charset="utf8mb4",
            cursorclass=pymysql.cursors.DictCursor,
            autocommit=True,
        )
        # Capa 2: la propia sesion se declara de solo lectura.
        with self._cn.cursor() as cur:
            cur.execute("SET SESSION TRANSACTION READ ONLY")

    def __enter__(self) -> "MoodleLectura":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.cerrar()

    def cerrar(self) -> None:
        try:
            self._cn.close()
        except Exception:
            pass

    # ----------------------------------------------------------- consultas --

    def _consultar(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        # Capa 3: cortafuegos en el propio cliente.
        if not sql.lstrip().upper().startswith("SELECT"):
            raise PermissionError(
                "MoodleLectura solo ejecuta SELECT. "
                "El asistente nunca escribe en Moodle."
            )
        with self._cn.cursor() as cur:
            cur.execute(sql, params)
            return list(cur.fetchall())

    # -------------------------------------------------------------- cursos --

    def cursos(self) -> list[dict[str, Any]]:
        """Cursos visibles, sin el curso del sitio (id 1)."""
        return self._consultar(
            f"""SELECT c.id, c.shortname, c.fullname, c.idnumber,
                       c.summary, c.startdate, c.enddate, c.visible,
                       cc.name AS categoria
                  FROM {self.p}course c
                  LEFT JOIN {self.p}course_categories cc ON cc.id = c.category
                 WHERE c.id > 1
                 ORDER BY c.shortname"""
        )

    def curso(self, course_id: int) -> dict[str, Any] | None:
        filas = self._consultar(
            f"""SELECT id, shortname, fullname, summary, startdate, enddate
                  FROM {self.p}course WHERE id = %s""",
            (course_id,),
        )
        return filas[0] if filas else None

    def resolver_curso(self, referencia: str | int) -> int | None:
        """Acepta un id numerico o un shortname como 'BDA-2026'."""
        try:
            cid = int(referencia)
            return cid if self.curso(cid) else None
        except (TypeError, ValueError):
            pass
        filas = self._consultar(
            f"SELECT id FROM {self.p}course WHERE shortname = %s", (str(referencia),)
        )
        return filas[0]["id"] if filas else None

    # --------------------------------------------------------- estructura --

    def modulos(self, course_id: int) -> list[dict[str, Any]]:
        """Actividades del curso en orden de aparicion."""
        return self._consultar(
            f"""SELECT cm.id AS cmid, m.name AS modname, cm.instance,
                       cm.course, cm.visible, cm.added,
                       cs.section AS secnum, cs.name AS secname
                  FROM {self.p}course_modules cm
                  JOIN {self.p}modules m ON m.id = cm.module
                  LEFT JOIN {self.p}course_sections cs ON cs.id = cm.section
                 WHERE cm.course = %s
                   AND cm.deletioninprogress = 0
                 ORDER BY cs.section, cm.id""",
            (course_id,),
        )

    def fecha_modificacion(self, mod: dict[str, Any],
                           adjuntos: list[dict[str, Any]] | None = None) -> int:
        """
        Cuando se toco por ultima vez una actividad, de verdad.

        `course_modules.added` es la fecha de CREACION del modulo y no se mueve
        al editarlo, asi que no sirve para detectar cambios. La fecha util es
        el maximo de tres cosas:

          1. el `timemodified` de la tabla del propio modulo (mdl_page,
             mdl_assign, ...), que cubre editar el texto o las fechas;
          2. el `timemodified` de sus ficheros, porque reemplazar un PDF no
             toca el `timemodified` del modulo pero si cambia lo que indexamos;
          3. el de las tablas hijas cuyo contenido tambien se indexa: los
             mensajes de un foro y los capitulos de un libro. Un foro cuyo
             ultimo mensaje es de hoy tiene contenido nuevo aunque el foro en
             si no se haya editado nunca.

        Devuelve un epoch. Si algo falla se cae a `added`, que es lo que habia
        antes: peor dato, pero nunca una excepcion que tumbe el indexado.
        """
        modname = mod["modname"]
        candidatas: list[int] = [int(mod.get("added") or 0)]

        # El nombre de tabla se interpola, asi que se valida contra la lista
        # cerrada antes de tocar el SQL. `modname` viene de mdl_modules, pero
        # no se concatena nada que no este en MODULOS_SOPORTADOS.
        if modname in MODULOS_SOPORTADOS:
            try:
                filas = self._consultar(
                    f"SELECT timemodified FROM {self.p}{modname} WHERE id = %s",
                    (mod["instance"],),
                )
                if filas and filas[0]["timemodified"]:
                    candidatas.append(int(filas[0]["timemodified"]))
            except Exception:
                pass

        if adjuntos is None:
            adjuntos = self.adjuntos(mod)
        for a in adjuntos:
            for clave in ("timemodified", "timecreated"):
                if a.get(clave):
                    candidatas.append(int(a[clave]))

        plantilla = SQL_FECHA_HIJAS.get(modname)
        if plantilla:
            try:
                filas = self._consultar(
                    plantilla.format(p=self.p), (mod["instance"],))
                if filas and filas[0]["ultima"]:
                    candidatas.append(int(filas[0]["ultima"]))
            except Exception:
                pass

        return max(candidatas)

    @staticmethod
    def nombre_seccion(fila: dict[str, Any]) -> str:
        nombre = (fila.get("secname") or "").strip()
        if nombre:
            return nombre[:150]
        num = fila.get("secnum")
        return "General" if num in (0, None) else f"Tema {num}"

    # ------------------------------------------------------------ ficheros --

    def _ruta_fichero(self, contenthash: str) -> Path:
        """Moodle guarda los ficheros en filedir/xx/yy/<contenthash>."""
        return self.moodledata / "filedir" / contenthash[0:2] / contenthash[2:4] / contenthash

    def ficheros_de_modulo(self, cmid: int, component: str,
                           filearea: str = "content") -> list[dict[str, Any]]:
        return self._consultar(
            f"""SELECT f.filename, f.contenthash, f.filesize, f.mimetype
                  FROM {self.p}files f
                  JOIN {self.p}context ctx ON ctx.id = f.contextid
                 WHERE ctx.contextlevel = %s
                   AND ctx.instanceid = %s
                   AND f.component = %s
                   AND f.filearea = %s
                   AND f.filename <> '.'
                   AND f.filesize > 0
                 ORDER BY f.filename""",
            (CONTEXT_MODULE, cmid, component, filearea),
        )

    def adjuntos(self, mod: dict[str, Any]) -> list[dict[str, Any]]:
        """
        Metadatos de TODOS los ficheros reales de una actividad.

        Es distinto de ficheros_de_modulo(), que sirve para extraer texto de un
        filearea concreto y descarta el resto. Aqui interesa el inventario
        completo para rag_chronology.activity_attachments: que se subio, cuanto
        pesa y cuando, aunque el contenido no sea indexable (un .zip, un .xlsx).

        Se excluyen:
          - filename = '.', que son las filas de directorio que Moodle crea.
          - filearea 'draft', borradores del editor que nunca se publicaron.
          - filesize = 0, marcadores sin contenido.
        """
        return self._consultar(
            f"""SELECT f.filename, f.contenthash, f.filesize, f.mimetype,
                       f.filearea, f.timecreated, f.timemodified
                  FROM {self.p}files f
                  JOIN {self.p}context ctx ON ctx.id = f.contextid
                 WHERE ctx.contextlevel = %s
                   AND ctx.instanceid = %s
                   AND f.component = %s
                   AND f.filearea <> 'draft'
                   AND f.filename <> '.'
                   AND f.filesize > 0
                 ORDER BY f.filearea, f.filename""",
            (CONTEXT_MODULE, mod["cmid"], f"mod_{mod['modname']}"),
        )

    def _texto_de_pdf(self, fila: dict[str, Any],
                      nombre: str) -> tuple[str, str | None, int]:
        """
        Texto de las primeras PDF_PAGINAS_MAX paginas de un PDF.

        Devuelve (texto, aviso, paginas_totales). Las paginas totales son las
        del documento original, no las leidas: es el dato con el que luego se
        avisa al estudiante de cuanto se queda fuera.

        Solo saca la capa de texto que el PDF ya trae. Un PDF escaneado (una
        foto de cada pagina) no tiene esa capa y devuelve vacio: eso NO es un
        error, es un PDF que necesitaria OCR, y se avisa como tal para no
        indexar un documento fantasma que luego no responde nada.
        """
        if PdfReader is None:
            return "", (f"{nombre}: es un PDF y falta pypdf en el venv "
                        "(pip install pypdf)"), 0

        ruta = self._ruta_fichero(fila["contenthash"])
        if not ruta.exists():
            return "", f"{nombre}: no encuentro el fichero en {ruta}", 0

        try:
            lector = PdfReader(str(ruta))
            if lector.is_encrypted:
                # Muchos PDF academicos van "cifrados" con clave vacia, que
                # solo impide imprimir. Ese caso se abre sin problema.
                try:
                    lector.decrypt("")
                except Exception:
                    return "", f"{nombre}: PDF protegido con clave", 0
            totales = len(lector.pages)
            # El recorte va AQUI, antes de extraer: no se gasta tiempo en
            # paginas que de todas formas no van a entrar al indice.
            paginas = [(pag.extract_text() or "").strip()
                       for pag in lector.pages[:PDF_PAGINAS_MAX]]
        except PermissionError:
            return "", (f"{nombre}: sin permiso para leer moodledata. "
                        "Anade al usuario al grupo www-data."), 0
        except Exception as e:
            return "", f"{nombre}: no he podido leer el PDF ({e})", 0

        # Doble salto entre paginas: fragmentar() parte por parrafos, asi que
        # de paso respeta los limites de pagina al trocear.
        salto = chr(10) * 2
        texto = salto.join(pag for pag in paginas if pag).strip()
        if not texto:
            return "", (f"{nombre}: PDF sin capa de texto ({totales} "
                        "paginas), haria falta OCR"), totales

        aviso = None
        if totales > PDF_PAGINAS_MAX:
            aviso = (f"{nombre}: indexadas {PDF_PAGINAS_MAX} de {totales} "
                     "paginas (regla del limite)")
        return texto, aviso, totales

    def _texto_de_docx(self, fila: dict[str, Any],
                       nombre: str) -> tuple[str, str | None, int]:
        """Igual que con los PDF: solo las primeras PDF_PAGINAS_MAX paginas."""
        ruta = self._ruta_fichero(fila["contenthash"])
        try:
            texto, totales = extraer_docx(str(ruta), PDF_PAGINAS_MAX)
        except FileNotFoundError:
            return "", f"{nombre}: no encuentro el fichero en {ruta}", 0
        except Exception as e:
            return "", f"{nombre}: no he podido leer el DOCX ({e})", 0
        if not texto:
            return "", f"{nombre}: DOCX sin texto", 0
        aviso = None
        if totales > PDF_PAGINAS_MAX:
            aviso = (f"{nombre}: indexadas {PDF_PAGINAS_MAX} de {totales} "
                     "paginas (regla del limite)")
        return texto, aviso, totales

    def texto_de_fichero(self, fila: dict[str, Any]) -> tuple[str, str | None, int]:
        """
        Devuelve (texto, aviso, paginas_totales).

        paginas_totales es 0 para todo lo que no sea un PDF: un .txt o un .md
        no tienen paginas, y decir 1 seria inventarse un dato que luego el
        asistente citaria como cierto.

        Solo extrae texto plano, PDF y DOCX. Un PPTX necesita un extractor
        aparte, y es mas honesto decirlo que indexar bytes ilegibles.
        """
        nombre = fila["filename"]
        mime = (fila.get("mimetype") or "").lower()
        es_texto = mime.startswith("text/") or nombre.lower().endswith(
            (".txt", ".md", ".csv", ".json", ".sql", ".html", ".htm")
        )
        es_pdf = mime == "application/pdf" or nombre.lower().endswith(".pdf")

        if es_pdf:
            return self._texto_de_pdf(fila, nombre)

        if nombre.lower().endswith(".docx"):
            return self._texto_de_docx(fila, nombre)

        if not es_texto:
            return "", f"{nombre}: formato {mime or 'desconocido'} no extraible todavia", 0

        ruta = self._ruta_fichero(fila["contenthash"])
        if not ruta.exists():
            return "", f"{nombre}: no encuentro el fichero en {ruta}", 0
        try:
            datos = ruta.read_bytes()
        except PermissionError:
            return "", (
                f"{nombre}: sin permiso para leer moodledata. "
                "Anade al usuario al grupo www-data o ejecuta el indexador como www-data."
            ), 0
        texto = datos.decode("utf-8", errors="replace")
        if nombre.lower().endswith((".html", ".htm")):
            texto = html_a_texto(texto)
        return texto.strip(), None, 0

    def estadisticas_entrega(self, course_id: int, inst: int) -> dict[str, int]:
        """
        Conteos de entregas de una tarea. Regla 6: solo para docentes.

        Devuelve SOLO agregados. Ningun id ni nombre de alumno sale de aqui, y
        la tabla de destino (activity_submission_stats) no tiene columna donde
        cupieran: el esquema impide el fallo, no solo este codigo.

        Si falta algun GRANT devuelve {} en vez de romper el indexado: estas
        cifras son un extra para el docente, no el corpus.
        """
        if self.con_vistas:
            matriculados = self._consultar(
                "SELECT n FROM v_matricula WHERE curso = %s AND rol = 'student'",
                (course_id,))
            entregas = self._consultar(
                "SELECT status, n, ultima FROM v_entregas WHERE tarea = %s", (inst,))
            return self._resumen_entregas(matriculados, entregas)

        try:
            matriculados = self._consultar(
                f"""SELECT COUNT(DISTINCT ue.userid) AS n
                      FROM {self.p}user_enrolments ue
                      JOIN {self.p}enrol e ON e.id = ue.enrolid
                      JOIN {self.p}context ctx
                           ON ctx.instanceid = e.courseid AND ctx.contextlevel = 50
                      JOIN {self.p}role_assignments ra
                           ON ra.contextid = ctx.id AND ra.userid = ue.userid
                      JOIN {self.p}role r ON r.id = ra.roleid
                     WHERE e.courseid = %s
                       AND ue.status = 0
                       AND r.shortname = 'student'""",
                (course_id,),
            )
            entregas = self._consultar(
                f"""SELECT status, COUNT(*) AS n, MAX(timemodified) AS ultima
                      FROM {self.p}assign_submission
                     WHERE assignment = %s AND latest = 1
                     GROUP BY status""",
                (inst,),
            )
        except Exception:
            # Lo mas probable: falta el GRANT (ver 05_grants_entregas.sql).
            return {}
        return self._resumen_entregas(matriculados, entregas)

    @staticmethod
    def _resumen_entregas(matriculados: list[dict], entregas: list[dict]) -> dict[str, int]:
        por_estado = {f["status"]: f for f in entregas}
        enviadas = por_estado.get("submitted", {})
        borradores = por_estado.get("draft", {})
        return {
            "enrolled_students_count": int(matriculados[0]["n"] if matriculados else 0),
            "submitted_count": int(enviadas.get("n") or 0),
            "draft_count": int(borradores.get("n") or 0),
            "last_submission_at": int(enviadas.get("ultima") or 0),
        }

    # -------------------------------------------------- contenido por tipo --

    def _agregar_ficheros(self, cmid: int, component: str, filearea: str,
                          partes: list[str], avisos: list[str]) -> int:
        """
        Anade a `partes` el texto de los ficheros y devuelve las paginas del
        mayor: es el que marca cuanto material queda sin indexar.
        """
        paginas = 0
        for fich in self.ficheros_de_modulo(cmid, component, filearea):
            texto, aviso, totales = self.texto_de_fichero(fich)
            if aviso:
                avisos.append(aviso)
            paginas = max(paginas, totales)
            if texto:
                partes.append(f"[Archivo: {fich['filename']}]\n{texto}")
        return paginas

    def contenido(self, mod: dict[str, Any]) -> dict[str, Any]:
        """
        Extrae titulo y texto de una actividad, segun su tipo.
        Devuelve {'titulo', 'texto', 'fechas', 'avisos'}.
        """
        modname = mod["modname"]
        inst = mod["instance"]
        cmid = mod["cmid"]
        avisos: list[str] = []
        fechas: dict[str, int] = {}
        partes: list[str] = []
        paginas = 0
        entregas: dict[str, int] = {}
        titulo = f"{modname} {inst}"

        if modname == "page":
            f = self._consultar(
                f"SELECT name, intro, content FROM {self.p}page WHERE id = %s", (inst,))
            if f:
                titulo = f[0]["name"]
                partes += [html_a_texto(f[0]["intro"]), html_a_texto(f[0]["content"])]

        elif modname == "assign":
            f = self._consultar(
                f"""SELECT name, intro, duedate, allowsubmissionsfromdate,
                           cutoffdate, gradingduedate, grade
                      FROM {self.p}assign WHERE id = %s""", (inst,))
            if f:
                r = f[0]
                titulo = r["name"]
                partes.append(html_a_texto(r["intro"]))
                fechas = {
                    "open_date": r["allowsubmissionsfromdate"],
                    "due_date": r["duedate"],
                    "cutoff_date": r["cutoffdate"],
                    "grading_due_date": r["gradingduedate"],
                }
                if r["grade"]:
                    partes.append(f"Calificacion maxima: {r['grade']} puntos.")
                # El enunciado suele venir en un archivo adjunto.
                paginas = self._agregar_ficheros(
                    cmid, "mod_assign", "introattachment", partes, avisos)
                # Conteos agregados para el docente (regla 6). No entran en
                # 'partes': no son material del curso y no deben indexarse ni
                # acabar en el contexto de un estudiante.
                entregas = self.estadisticas_entrega(mod["course"], inst)

        elif modname == "quiz":
            f = self._consultar(
                f"""SELECT name, intro, timeopen, timeclose
                      FROM {self.p}quiz WHERE id = %s""", (inst,))
            if f:
                titulo = f[0]["name"]
                partes.append(html_a_texto(f[0]["intro"]))
                fechas = {"open_date": f[0]["timeopen"], "due_date": f[0]["timeclose"]}

        elif modname == "resource":
            f = self._consultar(
                f"SELECT name, intro FROM {self.p}resource WHERE id = %s", (inst,))
            if f:
                titulo = f[0]["name"]
                partes.append(html_a_texto(f[0]["intro"]))
            paginas = self._agregar_ficheros(
                cmid, "mod_resource", "content", partes, avisos)

        elif modname == "folder":
            f = self._consultar(
                f"SELECT name, intro FROM {self.p}folder WHERE id = %s", (inst,))
            if f:
                titulo = f[0]["name"]
                partes.append(html_a_texto(f[0]["intro"]))
            paginas = self._agregar_ficheros(
                cmid, "mod_folder", "content", partes, avisos)

        elif modname == "forum":
            f = self._consultar(
                f"SELECT name, intro FROM {self.p}forum WHERE id = %s", (inst,))
            if f:
                titulo = f[0]["name"]
                partes.append(html_a_texto(f[0]["intro"]))
            # Las respuestas del docente en el foro suelen ser la mejor fuente
            # para preguntas frecuentes, asi que se indexan.
            posts = self._consultar(
                f"""SELECT d.name AS discusion, p.subject, p.message
                      FROM {self.p}forum_discussions d
                      JOIN {self.p}forum_posts p ON p.discussion = d.id
                     WHERE d.forum = %s
                     ORDER BY d.id, p.created
                     LIMIT 200""", (inst,))
            for po in posts:
                partes.append(
                    f"[Foro: {po['discusion']}] {po['subject']}\n"
                    f"{html_a_texto(po['message'])}"
                )

        elif modname == "url":
            f = self._consultar(
                f"SELECT name, intro, externalurl FROM {self.p}url WHERE id = %s", (inst,))
            if f:
                titulo = f[0]["name"]
                partes += [html_a_texto(f[0]["intro"]), f"Enlace: {f[0]['externalurl']}"]

        elif modname == "label":
            f = self._consultar(
                f"SELECT name, intro FROM {self.p}label WHERE id = %s", (inst,))
            if f:
                titulo = (f[0]["name"] or "Etiqueta")[:255]
                partes.append(html_a_texto(f[0]["intro"]))

        elif modname == "book":
            f = self._consultar(
                f"SELECT name, intro FROM {self.p}book WHERE id = %s", (inst,))
            if f:
                titulo = f[0]["name"]
                partes.append(html_a_texto(f[0]["intro"]))
            caps = self._consultar(
                f"""SELECT title, content FROM {self.p}book_chapters
                     WHERE bookid = %s AND hidden = 0 ORDER BY pagenum""", (inst,))
            for cap in caps:
                partes.append(f"[Capitulo: {cap['title']}]\n{html_a_texto(cap['content'])}")

        texto = "\n\n".join(p for p in partes if p and p.strip())
        return {
            "titulo": (titulo or "Sin titulo")[:255],
            "texto": texto,
            "fechas": {k: v for k, v in fechas.items() if v},
            "avisos": avisos,
            # Regla 5. paginas = 0 significa "no aplica" (una etiqueta, un
            # foro), no "cero paginas".
            "paginas": paginas,
            "truncado": bool(paginas and paginas > PDF_PAGINAS_MAX),
            # Regla 6. Vacio para todo lo que no sea una tarea.
            "entregas": entregas,
        }

    def resumen_modificacion(self, course_id: int) -> dict[int, int]:
        """
        {cmid: epoch de ultima modificacion} para todo el curso.

        Es la version ligera de documentos(): no extrae texto ni abre
        ficheros, solo consulta fechas. Sirve para decidir si merece la pena
        reindexar antes de pagar el coste de leer PDFs y llamar a Ollama.
        """
        salida: dict[int, int] = {}
        for mod in self.modulos(course_id):
            if mod["modname"] not in MODULOS_SOPORTADOS:
                continue
            salida[mod["cmid"]] = self.fecha_modificacion(mod)
        return salida

    def documentos(self, course_id: int) -> list[dict[str, Any]]:
        """Todas las actividades indexables del curso, con su texto extraido."""
        salida = []
        for mod in self.modulos(course_id):
            if mod["modname"] not in MODULOS_SOPORTADOS:
                continue
            cont = self.contenido(mod)
            # Se leen una sola vez y se pasan a fecha_modificacion(), que si
            # no volveria a consultarlos por su cuenta.
            adjuntos = self.adjuntos(mod)
            salida.append({
                "cmid": mod["cmid"],
                "module_type": mod["modname"],
                "visible": bool(mod["visible"]),
                "added": mod["added"],
                "modificado": self.fecha_modificacion(mod, adjuntos),
                "section_name": self.nombre_seccion(mod),
                "adjuntos": adjuntos,
                **cont,
            })
        return salida
