"""Composicion: une el dominio con sus adaptadores."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .api.auth import Limitador
from .api.rutas import rutas
from .config import ajustes
from .dominio.modelos import CursoInexistente, ModeloNoDisponible
from .dominio.servicio import ServicioRAG

log = logging.getLogger("helizllama")


@asynccontextmanager
async def ciclo(app: FastAPI):
    from .adaptadores.moodle import IndexadorAdapter, MoodleAdapter
    from .adaptadores.ollama import OllamaAdapter
    from .adaptadores.pgvector import PgvectorAdapter, crear_pool

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    a, s = ajustes(), app.state
    pool = crear_pool(a)
    await pool.open()
    try:
        async with httpx.AsyncClient(follow_redirects=False) as http:
            s.ajustes, s.bd, s.ollama = a, PgvectorAdapter(a, pool), OllamaAdapter(a, http)
            s.contenido, s.limitador = MoodleAdapter(), Limitador(a.peticiones_minuto)
            s.indexador = IndexadorAdapter(s.bd)
            await s.indexador.cerrar_huerfanos()
            s.rag = ServicioRAG(s.ollama, s.ollama, s.bd, s.bd, s.contenido, k=a.k,
                                distancia_max=a.distancia_max, zona=a.zona_horaria)
            yield
    finally:
        await pool.close()


def crear_app(lifespan=ciclo, docs: bool = False) -> FastAPI:
    app = FastAPI(title="HelizLlama: orquestador RAG", version="1.0.0", lifespan=lifespan,
                  docs_url="/docs" if docs else None, redoc_url=None,
                  openapi_url="/openapi.json" if docs else None)
    app.include_router(rutas)

    @app.exception_handler(ModeloNoDisponible)
    async def sin_modelo(_: Request, __: ModeloNoDisponible) -> JSONResponse:
        return JSONResponse({"detail": "modelo no disponible"}, 503, {"Retry-After": "30"})

    @app.exception_handler(CursoInexistente)
    async def sin_curso(_: Request, __: CursoInexistente) -> JSONResponse:
        return JSONResponse({"detail": "curso no encontrado"}, 404)

    return app


def produccion() -> FastAPI:
    return crear_app(docs=ajustes().docs)
