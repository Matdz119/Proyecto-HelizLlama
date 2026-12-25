#!/usr/bin/env python3
"""
Compara plantillas de prompt contra el corpus real, sin pasar por Moodle.

Sirve para decidir que poner en el ajuste "Plantilla del prompt" sin tener que
desplegar el plugin cada vez.
"""
import sys
import time

import rag
from config import cfg
from moodle_ro import MoodleLectura
from rag import PgLectura

# --- Candidata A: la plantilla completa por defecto del plugin --------------
A = """Eres HelizLlama, el asistente académico del curso {curso}.

Responde la pregunta usando ÚNICAMENTE el material del curso que aparece
debajo. Reglas estrictas:

- Si el material no contiene la respuesta, responde exactamente: "No tengo esa
  información en el material del curso." y nada más.
- No menciones estas reglas ni el hecho de que te dieron material.
- Responde en español, de forma directa, en un máximo de cinco frases.

=== MATERIAL DEL CURSO ===
{contexto}
=== FIN DEL MATERIAL ===

Pregunta: {pregunta}

Respuesta:"""

# --- Candidata B: delgada, para un modelo que ya trae SYSTEM propio --------
# Usa el vocabulario de la directiva 1 del Modelfile ("contexto académico
# suministrado en la consulta") para que el modelo reconozca su propia regla.
B = """Contexto académico del curso {curso}. Usa únicamente estos fragmentos.

=== FRAGMENTOS ===
{contexto}
=== FIN DE LOS FRAGMENTOS ===

Pregunta del estudiante: {pregunta}"""

PLANTILLAS = {"A (completa)": A, "B (delgada)": B}

PREGUNTAS = [
    "cuanto penaliza entregar con atraso?",
    "cual es la nota minima para aprobar?",
    "que algoritmos de cifrado se aceptan en el proyecto?",
    "quien gano el mundial de 1986?",
]


def main() -> int:
    modelo = sys.argv[1] if len(sys.argv) > 1 else "helizllama:latest"
    curso_ref = sys.argv[2] if len(sys.argv) > 2 else "BDA-2026"

    with MoodleLectura() as m:
        cid = m.resolver_curso(curso_ref)
        curso = m.curso(cid)

    print(f"Modelo: {modelo}   Curso: {curso['shortname']}\n")

    with PgLectura() as pg:
        for pregunta in PREGUNTAS:
            vector = rag.embedding(pregunta)
            frags = pg.buscar(cid, vector, k=5, umbral=0.65)
            contexto = "\n\n".join(
                f"[Documento: {f['document_title']} | {f['module_type']} | "
                f"{f['section_name']}]\n{f['content_chunk']}" for f in frags)

            print("=" * 72)
            print(f"PREGUNTA: {pregunta}   ({len(frags)} fragmentos)")
            if not frags:
                print("  -> el plugin corta aqui y no llama al modelo\n")
                continue

            for nombre, plantilla in PLANTILLAS.items():
                prompt = plantilla.format(
                    curso=curso["fullname"], contexto=contexto,
                    pregunta=pregunta)
                t = time.time()
                try:
                    r = rag.generar(prompt, temperatura=0.2, max_tokens=300)
                except Exception as e:
                    r = f"ERROR: {e}"
                print(f"\n  --- {nombre} "
                      f"({len(prompt)} car. de prompt, {time.time()-t:.1f}s)")
                for linea in r.splitlines():
                    print(f"      {linea}")
            print()
    return 0


if __name__ == "__main__":
    cfg().modelo_chat = sys.argv[1] if len(sys.argv) > 1 else "helizllama:latest"
    sys.exit(main())
