from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from ..dominio.modelos import Identidad
from . import esquemas as e
from .auth import mismo_curso, requiere

rutas = APIRouter()

# Usuario de las tareas automaticas de Moodle; ninguna persona tiene el id 0.
SISTEMA = "0"


@rutas.get("/health", response_model=e.Salud, tags=["estado"])
async def salud(request: Request, response: Response) -> e.Salud:
    s = request.app.state
    previo = getattr(s, "salud", None)
    if not previo or time.monotonic() - previo[0] > 10:
        previo = (time.monotonic(), await s.bd.disponible(), await s.ollama.disponible())
        s.salud = previo
    _, bd, ollama = previo
    if not bd:
        response.status_code = 503
    return e.Salud(status="down" if not bd else "ok" if ollama else "degraded",
                   database=bd, ollama=ollama)


# /v1/ask es el nombre que usa el capitulo de evaluacion de la tesis.
@rutas.post("/v1/ask", response_model=e.ChatSalida, tags=["chat"], include_in_schema=False)
@rutas.post("/v1/chat", response_model=e.ChatSalida, tags=["chat"])
async def chat(datos: e.ChatEntrada, request: Request,
               quien: Identidad = Depends(requiere("chat"))) -> e.ChatSalida:
    mismo_curso(quien, datos.course_id)
    if datos.include_contexts and not quien.rol.es_docente:
        raise HTTPException(403, "include_contexts no está permitido para estudiantes")
    request.app.state.limitador.comprobar(quien.usuario)
    r = await request.app.state.rag.responder(quien, datos.question)
    # Una fuente por documento; las citas completas quedan en la base.
    fuentes = {f.url: f for f in reversed(r.fragmentos)}
    lat = r.latencias
    return e.ChatSalida(
        answer=r.texto, mode=r.modo, model=r.modelo, out_of_context=r.fuera_de_contexto,
        message_id=r.mensaje_id,
        sources=[e.Fuente(title=f.titulo, url=f.url, type=f.tipo, similarity=f.similitud)
                 for f in reversed(fuentes.values())],
        latency=e.Tiempos(embedding_ms=lat.embedding, search_ms=lat.busqueda,
                          retrieval_ms=lat.recuperacion, llm_ms=lat.llm, total_ms=lat.total),
        contexts=[f.texto for f in r.fragmentos] if datos.include_contexts else None)


@rutas.post("/v1/feedback", response_model=e.FeedbackSalida, tags=["chat"])
async def valorar(datos: e.FeedbackEntrada, request: Request,
                  quien: Identidad = Depends(requiere("feedback"))) -> e.FeedbackSalida:
    mismo_curso(quien, datos.course_id)
    request.app.state.limitador.comprobar(quien.usuario)
    return e.FeedbackSalida(saved=await request.app.state.bd.valorar(
        quien, datos.message_id, datos.useful, datos.comment))


def _docente(quien: Identidad, curso_id: int) -> None:
    mismo_curso(quien, curso_id)
    if not quien.rol.es_docente:
        raise HTTPException(403, "solo docentes y gestores")


@rutas.post("/v1/index", response_model=e.IndexSalida, status_code=202, tags=["indexación"])
async def indexar(datos: e.IndexEntrada, request: Request,
                  quien: Identidad = Depends(requiere("index"))) -> e.IndexSalida:
    _docente(quien, datos.course_id)
    if quien.usuario != SISTEMA:
        request.app.state.limitador.comprobar(quien.usuario)
    await request.app.state.contenido.curso(datos.course_id)
    trabajo, nuevo = await request.app.state.indexador.solicitar(
        datos.course_id, datos.rebuild, datos.only_if_changed)
    return e.IndexSalida(job_id=trabajo, status="accepted" if nuevo else "already_running")


@rutas.get("/v1/index/{job_id}", response_model=e.TrabajoSalida, tags=["indexación"])
async def estado_indexacion(job_id: int, request: Request,
                            quien: Identidad = Depends(requiere("index"))) -> e.TrabajoSalida:
    _docente(quien, quien.curso_id)
    t = await request.app.state.indexador.estado(quien.curso_id, job_id)
    if not t:
        raise HTTPException(404, "trabajo no encontrado")
    return e.TrabajoSalida(status=t.pop("job_status"), **t)
