#!/usr/bin/env python3
"""
Prueba la recuperacion de extremo a extremo sin necesidad de un cliente MCP.

Tres modos:

    python3 prueba_rag.py --diagnostico
    python3 prueba_rag.py --curso BDA-2026 --pregunta "cuanto penaliza un atraso?"
    python3 prueba_rag.py --curso BDA-2026 --pregunta "..." --responder

Con --responder ademas construye el prompt con el contexto recuperado y se lo
manda a Mistral, que es el flujo completo que acabara ejecutando el plugin.
Sin --responder solo muestra que fragmentos se recuperaron y con que
similitud, que es lo que conviene mirar primero cuando una respuesta sale mal:
casi siempre el problema esta en la recuperacion, no en el modelo.
"""

from __future__ import annotations

import argparse
import sys
import time

import rag
from moodle_ro import MoodleLectura
from rag import PgLectura

PLANTILLA = """Eres HelizLlama, el asistente academico del curso {curso}.

Responde la pregunta del estudiante usando UNICAMENTE el material del curso
que aparece debajo. Reglas:

- Si el material no contiene la respuesta, di exactamente: "No tengo esa
  informacion en el material del curso." No inventes ni completes con
  conocimiento general.
- Cita el documento del que sacas cada dato.
- Responde en espanol, de forma directa, en un maximo de cinco frases.

=== MATERIAL DEL CURSO ===
{contexto}
=== FIN DEL MATERIAL ===

Pregunta del estudiante: {pregunta}

Respuesta:"""


def diagnostico() -> int:
    print("=== Diagnostico ===")
    fallos = 0

    try:
        with MoodleLectura() as m:
            cursos = m.cursos()
        print(f"  MariaDB (solo lectura)  OK  - {len(cursos)} cursos")
        for c in cursos:
            print(f"      [{c['id']}] {c['shortname']}")
    except Exception as e:
        print(f"  MariaDB  FALLO: {e}")
        fallos += 1

    try:
        with PgLectura() as pg:
            with pg._cn.cursor() as cur:
                cur.execute(
                    "SELECT COUNT(*) AS n FROM rag_knowledge.document_chunks")
                n = cur.fetchone()["n"]
        print(f"  PostgreSQL/pgvector     OK  - {n} fragmentos indexados")
    except Exception as e:
        print(f"  PostgreSQL  FALLO: {e}")
        fallos += 1

    try:
        t = time.time()
        v = rag.embedding("prueba")
        print(f"  Ollama embeddings       OK  - {len(v)} dims "
              f"en {time.time() - t:.1f} s")
    except Exception as e:
        print(f"  Ollama  FALLO: {e}")
        fallos += 1

    return 1 if fallos else 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Prueba de recuperacion RAG")
    ap.add_argument("--diagnostico", action="store_true")
    ap.add_argument("--curso")
    ap.add_argument("--pregunta")
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--umbral", type=float, default=0.65)
    ap.add_argument("--responder", action="store_true",
                    help="genera la respuesta con Mistral")
    ap.add_argument("--sin-contexto", action="store_true",
                    help="pregunta a Mistral sin material, para comparar")
    args = ap.parse_args()

    if args.diagnostico:
        return diagnostico()

    if not args.curso or not args.pregunta:
        ap.print_help()
        return 1

    with MoodleLectura() as m:
        cid = m.resolver_curso(args.curso)
        if cid is None:
            print(f"No encuentro el curso '{args.curso}'", file=sys.stderr)
            return 1
        curso = m.curso(cid)

    print(f"Curso    : {curso['shortname']} - {curso['fullname']} (id {cid})")
    print(f"Pregunta : {args.pregunta}")
    print()

    t0 = time.time()
    vector = rag.embedding(args.pregunta)
    t_embed = time.time() - t0

    with PgLectura() as pg:
        est = pg.estado_indice(cid)
        if not est["indexado"]:
            print("El curso no esta indexado. Ejecuta primero:")
            print(f"  python3 indexador.py --curso {args.curso}")
            return 1
        t0 = time.time()
        res = pg.buscar(cid, vector, k=args.k, umbral=args.umbral)
        t_busq = time.time() - t0

    print(f"=== Recuperacion ({len(res)} fragmentos, "
          f"embedding {t_embed:.2f} s, busqueda {t_busq * 1000:.0f} ms) ===")
    if not res:
        print("  Nada supera el umbral. El material no cubre la pregunta.")
    for i, r in enumerate(res, 1):
        print(f"\n  [{i}] similitud {r['similitud']}  "
              f"<- {r['document_title']} ({r['module_type']}, {r['section_name']})")
        texto = r["content_chunk"].replace("\n", " ")
        print(f"      {texto[:300]}{'...' if len(texto) > 300 else ''}")

    if args.sin_contexto:
        print("\n=== Respuesta SIN material (para comparar) ===")
        t0 = time.time()
        print(rag.generar(
            f"Responde en espanol, en maximo cinco frases.\n\n"
            f"Pregunta: {args.pregunta}"))
        print(f"\n  ({time.time() - t0:.1f} s)")

    if args.responder:
        if not res:
            print("\n=== Respuesta ===")
            print("No tengo esa informacion en el material del curso.")
            print("  (sin recuperacion no se llama al modelo: asi es como el")
            print("   asistente evita inventarse la respuesta)")
            return 0

        contexto = "\n\n".join(
            f"[Documento: {r['document_title']} | {r['module_type']} | "
            f"{r['section_name']}]\n{r['content_chunk']}"
            for r in res
        )
        prompt = PLANTILLA.format(
            curso=curso["shortname"], contexto=contexto, pregunta=args.pregunta)

        print(f"\n=== Respuesta CON material "
              f"({len(contexto)} caracteres de contexto) ===")
        t0 = time.time()
        print(rag.generar(prompt))
        print(f"\n  ({time.time() - t0:.1f} s)")

    return 0


if __name__ == "__main__":
    sys.exit(main())
