#!/usr/bin/env python3
"""
Servidor MCP de HelizLlama: recuperacion de SOLO LECTURA sobre el corpus
del curso.

Todas las herramientas leen. No hay ni una que escriba, y no es una promesa
del codigo: las conexiones se abren contra roles sin privilegio de escritura
sobre Moodle y con la sesion de PostgreSQL en modo read-only. La herramienta
`verificar_solo_lectura` lo demuestra ejecutando escrituras y comprobando que
las cuatro fallan.

Transporte stdio: lo lanza el cliente (OpenClaw, Claude Code) como proceso
hijo. No abre ningun puerto.
"""

from __future__ import annotations

import sys

# SDK 2.x: FastMCP se renombro a MCPServer y mcp.server.fastmcp ya no existe.
from mcp.server.mcpserver import MCPServer

import rag
from moodle_ro import MoodleLectura
from rag import PgLectura, json_seguro

# El nombre va posicional; en 2.x el segundo posicional es `title`, no
# `instructions`, asi que todo lo demas se pasa por clave.
mcp = MCPServer(
    "helizllama-lectura",
    description="Recuperacion de solo lectura sobre el material de cursos de Moodle",
)


def _resolver(referencia: str) -> tuple[int, str] | tuple[None, str]:
    """Traduce 'BDA-2026' o '2' al id numerico del curso."""
    with MoodleLectura() as m:
        cid = m.resolver_curso(referencia)
        if cid is None:
            disponibles = ", ".join(c["shortname"] for c in m.cursos())
            return None, f"No existe el curso '{referencia}'. Disponibles: {disponibles}"
        return cid, ""


# --------------------------------------------------------------- inventario --

@mcp.tool()
def listar_cursos() -> str:
    """
    Lista los cursos de Moodle con su id, codigo corto y nombre.

    Es el punto de partida: el resto de herramientas aceptan el codigo corto
    (por ejemplo BDA-2026) o el id numerico.
    """
    with MoodleLectura() as m:
        cursos = m.cursos()
    if not cursos:
        return "No hay cursos en este Moodle."
    lineas = [f"{len(cursos)} curso(s):", ""]
    for c in cursos:
        vis = "" if c["visible"] else "  [oculto]"
        lineas.append(f"  [{c['id']}] {c['shortname']} - {c['fullname']}{vis}")
        if c.get("categoria"):
            lineas.append(f"        categoria: {c['categoria']}")
    return "\n".join(lineas)


@mcp.tool()
def estado_indice(curso: str) -> str:
    """
    Dice si un curso esta indexado en pgvector y con cuantos fragmentos.

    Consultar esto ANTES de buscar evita confundir "no hay informacion" con
    "el curso nunca se indexo", que son dos problemas distintos.

    Args:
        curso: codigo corto (BDA-2026) o id numerico del curso.
    """
    cid, err = _resolver(curso)
    if cid is None:
        return err
    with PgLectura() as pg:
        est = pg.estado_indice(cid)
        docs = pg.documentos_indexados(cid) if est["indexado"] else []

    if not est["indexado"]:
        return (
            f"El curso {curso} (id {cid}) NO esta indexado.\n"
            f"Versiones registradas: {len(est['versiones'])}.\n"
            f"Para indexarlo:  python3 indexador.py --curso {curso}"
        )

    v = est["version_activa"]
    lineas = [
        f"Curso {curso} (id {cid}) indexado.",
        f"  version activa : v{v['version_number']} (activada {v['activated_at']})",
        f"  documentos     : {v['documentos']}",
        f"  fragmentos     : {v['fragmentos']}",
        "",
        "Documentos indexados:",
    ]
    for d in docs:
        lineas.append(
            f"  [{d['module_type']:<8}] {d['document_title'][:50]:<50} "
            f"{d['fragmentos']:>3} frag.  ({d['section_name']})"
        )
    return "\n".join(lineas)


@mcp.tool()
def documentos_del_curso(curso: str) -> str:
    """
    Lista las actividades que Moodle tiene en el curso ahora mismo, leidas en
    vivo de MariaDB.

    Sirve para comparar con estado_indice y detectar material nuevo que
    todavia no se ha indexado.

    Args:
        curso: codigo corto o id numerico del curso.
    """
    cid, err = _resolver(curso)
    if cid is None:
        return err
    with MoodleLectura() as m:
        mods = m.modulos(cid)
    if not mods:
        return f"El curso {curso} no tiene actividades."

    lineas = [f"{len(mods)} actividad(es) en {curso}:", ""]
    seccion = None
    for mod in mods:
        sec = MoodleLectura.nombre_seccion(mod)
        if sec != seccion:
            seccion = sec
            lineas.append(f"  -- {sec} --")
        vis = "" if mod["visible"] else "  [oculta]"
        lineas.append(f"    cmid {mod['cmid']:<5} {mod['modname']:<9}{vis}")
    return "\n".join(lineas)


# ---------------------------------------------------------------- busqueda --

@mcp.tool()
def buscar_en_curso(curso: str, pregunta: str, k: int = 5,
                    umbral: float = 0.65) -> str:
    """
    Busca en el material del curso los fragmentos mas relevantes para una
    pregunta, por similitud semantica (distancia coseno sobre pgvector).

    Esta es la herramienta principal. Devuelve el texto literal del material
    con su procedencia, para responder CITANDO el curso y no de memoria. Si
    no devuelve nada, lo correcto es decir que no hay informacion en el
    material, no improvisar una respuesta.

    Args:
        curso: codigo corto (BDA-2026) o id numerico.
        pregunta: la pregunta en lenguaje natural.
        k: cuantos fragmentos recuperar (por defecto 5).
        umbral: distancia coseno maxima aceptada, de 0 a 2. Mas bajo es mas
            estricto. Por defecto 0.65.
    """
    cid, err = _resolver(curso)
    if cid is None:
        return err

    with PgLectura() as pg:
        est = pg.estado_indice(cid)
        if not est["indexado"]:
            return (f"El curso {curso} no esta indexado todavia, asi que no hay "
                    f"material donde buscar. Ejecuta el indexador primero.")
        try:
            vector = rag.embedding(pregunta)
        except Exception as e:
            return f"No pude vectorizar la pregunta (Ollama): {e}"

        resultados = pg.buscar(cid, vector, k=k, umbral=umbral)

    if not resultados:
        return (
            f"Ningun fragmento del curso {curso} supera el umbral de similitud "
            f"({umbral}) para esa pregunta.\n"
            f"El material indexado no cubre el tema. La respuesta honesta es "
            f"decir que no hay informacion disponible."
        )

    lineas = [f"{len(resultados)} fragmento(s) relevantes en {curso}:", ""]
    for i, r in enumerate(resultados, 1):
        lineas += [
            f"--- Fragmento {i} "
            f"(similitud {r['similitud']}, distancia {r['distancia']}) ---",
            f"Fuente: {r['document_title']}  [{r['module_type']}]"
            f"  seccion: {r['section_name']}",
            f"URL: {r['source_url']}",
            "",
            r["content_chunk"],
            "",
        ]
    return "\n".join(lineas)


@mcp.tool()
def cronologia_curso(curso: str) -> str:
    """
    Devuelve las actividades del curso con sus fechas de apertura, entrega y
    cierre, ordenadas por fecha de entrega.

    Para preguntas del tipo "que tengo que entregar", "cuando cierra" o
    "que viene despues". Las fechas salen de la cronologia sincronizada, no
    del texto, asi que no dependen de que el modelo las lea bien.

    Args:
        curso: codigo corto o id numerico del curso.
    """
    cid, err = _resolver(curso)
    if cid is None:
        return err
    with PgLectura() as pg:
        acts = pg.cronologia(cid)
    if not acts:
        return (f"No hay cronologia sincronizada para {curso}. "
                f"Ejecuta:  python3 indexador.py --curso {curso}")

    con_fecha = [a for a in acts if a["due_date"]]
    sin_fecha = [a for a in acts if not a["due_date"]]

    lineas = [f"Cronologia de {curso} (id {cid}):", ""]
    if con_fecha:
        lineas.append("Con fecha de entrega:")
        for a in con_fecha:
            lineas.append(
                f"  {a['due_date']:%Y-%m-%d %H:%M}  "
                f"[{a['module_type']:<8}] {a['activity_title']}"
            )
            if a["cutoff_date"]:
                lineas.append(f"      cierre definitivo: {a['cutoff_date']:%Y-%m-%d %H:%M}")
        lineas.append("")
    if sin_fecha:
        lineas.append(f"Sin fecha ({len(sin_fecha)}): " +
                      ", ".join(a["activity_title"][:40] for a in sin_fecha))
    return "\n".join(lineas)


@mcp.tool()
def contenido_actividad(cmid: int) -> str:
    """
    Devuelve el texto completo de una actividad concreta, leido en vivo de
    Moodle por su cmid.

    Util cuando buscar_en_curso devuelve un fragmento y hace falta el
    documento entero para contestar con precision.

    Args:
        cmid: id del modulo de curso, tal como lo muestran las otras herramientas.
    """
    with MoodleLectura() as m:
        filas = m._consultar(
            f"""SELECT cm.id AS cmid, cm.course, cm.instance, cm.visible,
                       cm.added, mo.name AS modname,
                       cs.section AS secnum, cs.name AS secname
                  FROM {m.p}course_modules cm
                  JOIN {m.p}modules mo ON mo.id = cm.module
                  LEFT JOIN {m.p}course_sections cs ON cs.id = cm.section
                 WHERE cm.id = %s AND cm.deletioninprogress = 0""",
            (cmid,),
        )
        if not filas:
            return f"No existe ninguna actividad con cmid {cmid}."
        mod = filas[0]
        cont = m.contenido(mod)
        curso = m.curso(mod["course"])

    lineas = [
        f"{cont['titulo']}  [{mod['modname']}]",
        f"Curso: {curso['shortname'] if curso else mod['course']}"
        f"   Seccion: {MoodleLectura.nombre_seccion(mod)}",
    ]
    if cont["fechas"]:
        lineas.append(f"Fechas (epoch): {cont['fechas']}")
    lineas += ["", cont["texto"] or "(sin texto extraible)"]
    for a in cont["avisos"]:
        lineas.append(f"\n[aviso] {a}")
    return "\n".join(lineas)


# ------------------------------------------------------------ verificacion --

@mcp.tool()
def verificar_solo_lectura() -> str:
    """
    Comprueba empiricamente que este servidor no puede escribir.

    Intenta un INSERT, un UPDATE y un DELETE contra Moodle y una escritura
    contra PostgreSQL. Las cuatro deben fallar. Devuelve el error exacto de
    cada una, de modo que sirve como evidencia y no como declaracion.
    """
    lineas = ["Comprobacion de solo lectura:", ""]

    pruebas_my = [
        ("INSERT en Moodle", "INSERT INTO {p}course (fullname, shortname) VALUES ('x','x')"),
        ("UPDATE en Moodle", "UPDATE {p}course SET fullname='x' WHERE id=1"),
        ("DELETE en Moodle", "DELETE FROM {p}course WHERE id=999999"),
    ]
    try:
        with MoodleLectura() as m:
            for etiqueta, plantilla in pruebas_my:
                sql = plantilla.format(p=m.p)
                try:
                    # Se salta el cortafuegos del cliente a proposito, para que
                    # la prueba la resuelva MariaDB y no el codigo de Python.
                    with m._cn.cursor() as cur:
                        cur.execute(sql)
                    lineas.append(f"  {etiqueta:<18} PASO - ESTO ES UN PROBLEMA")
                except Exception as e:
                    lineas.append(f"  {etiqueta:<18} denegado: {str(e)[:90]}")

            lineas.append("")
            try:
                m._consultar(f"SELECT COUNT(*) AS n FROM {m.p}user")
                lineas.append("  SELECT en mdl_user    PASO - no deberia tener acceso")
            except Exception as e:
                lineas.append(f"  SELECT en mdl_user    denegado: {str(e)[:90]}")

            n = m._consultar(f"SELECT COUNT(*) AS n FROM {m.p}course")[0]["n"]
            lineas.append(f"  SELECT en mdl_course  OK ({n} cursos) - la lectura si funciona")
    except Exception as e:
        lineas.append(f"  No pude conectar a Moodle: {e}")

    lineas.append("")
    try:
        with PgLectura() as pg:
            with pg._cn.cursor() as cur:
                try:
                    cur.execute(
                        "INSERT INTO rag_knowledge.index_versions "
                        "(moodle_course_id, version_number, index_status) "
                        "VALUES (-1, 1, 'shadow')"
                    )
                    lineas.append("  INSERT en pgvector  PASO - ESTO ES UN PROBLEMA")
                except Exception as e:
                    lineas.append(f"  INSERT en pgvector  denegado: {str(e)[:90]}")
            with pg._cn.cursor() as cur:
                cur.execute("SELECT COUNT(*) AS n FROM rag_knowledge.document_chunks")
                lineas.append(f"  SELECT en pgvector  OK - la lectura si funciona")
    except Exception as e:
        lineas.append(f"  No pude conectar a PostgreSQL: {e}")

    return "\n".join(lineas)


@mcp.tool()
def diagnostico() -> str:
    """
    Comprueba las tres dependencias del servidor: MariaDB, PostgreSQL y
    Ollama. Ejecutar esto primero cuando algo no responde.
    """
    lineas = ["Diagnostico de HelizLlama:", ""]

    try:
        with MoodleLectura() as m:
            n = len(m.cursos())
        lineas.append(f"  MariaDB (solo lectura) OK - {n} cursos visibles")
    except Exception as e:
        lineas.append(f"  MariaDB FALLO: {e}")

    try:
        with PgLectura() as pg:
            with pg._cn.cursor() as cur:
                cur.execute("SELECT COUNT(*) AS n FROM rag_knowledge.document_chunks")
                n = cur.fetchone()["n"]
        lineas.append(f"  PostgreSQL/pgvector OK - {n} fragmentos indexados")
    except Exception as e:
        lineas.append(f"  PostgreSQL FALLO: {e}")

    try:
        v = rag.embedding("prueba de conexion")
        lineas.append(f"  Ollama OK - embedding de {len(v)} dimensiones")
    except Exception as e:
        lineas.append(f"  Ollama FALLO: {e}")

    return "\n".join(lineas)


if __name__ == "__main__":
    try:
        mcp.run(transport="stdio")
    except KeyboardInterrupt:
        sys.exit(0)
