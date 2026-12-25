"""Adaptador de Ollama: embeddings y generacion, con cola para la GPU."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from ..config import Ajustes
from ..dominio.modelos import Generacion, ModeloNoDisponible

log = logging.getLogger("helizllama")


class OllamaAdapter:
    def __init__(self, a: Ajustes, cliente: httpx.AsyncClient) -> None:
        self.a, self.http, self.modelo = a, cliente, a.modelo_chat
        self._turno = asyncio.Semaphore(a.concurrencia)
        self._en_cola = 0

    async def _post(self, ruta: str, carga: dict[str, Any], timeout: float) -> dict[str, Any]:
        try:
            r = await self.http.post(self.a.ollama_url.rstrip("/") + ruta, json=carga,
                                     timeout=httpx.Timeout(timeout, connect=5))
            r.raise_for_status()
            datos = r.json()
        except (httpx.HTTPError, ValueError) as e:
            log.warning("Ollama fallo en %s: %s", ruta, type(e).__name__)
            raise ModeloNoDisponible("Ollama no responde") from e
        if not isinstance(datos, dict):
            raise ModeloNoDisponible("respuesta inesperada de Ollama")
        return datos

    async def _en_turno(self, *args: Any) -> dict[str, Any]:
        if self._en_cola >= self.a.cola_max:
            raise ModeloNoDisponible("cola llena")
        self._en_cola += 1
        try:
            async with self._turno:
                return await self._post(*args)
        finally:
            self._en_cola -= 1

    async def vectorizar(self, texto: str) -> list[float]:
        d = await self._en_turno("/api/embed", {"model": self.a.modelo_embed, "input": texto},
                                 self.a.embed_timeout)
        vector = (d.get("embeddings") or [None])[0]
        if not isinstance(vector, list) or len(vector) != self.a.dim_embed:
            raise ModeloNoDisponible("el embedding no tiene la dimension esperada")
        return [float(x) for x in vector]

    async def generar(self, prompt: str) -> Generacion:
        d = await self._en_turno("/api/generate", {
            "model": self.modelo, "prompt": prompt, "stream": False,
            "options": {"temperature": self.a.temperatura, "top_p": self.a.top_p,
                        "num_predict": self.a.max_tokens, "num_ctx": self.a.num_ctx},
        }, self.a.chat_timeout)
        return Generacion(str(d.get("response") or "").strip(),
                          d.get("prompt_eval_count"), d.get("eval_count"))

    async def disponible(self) -> bool:
        try:
            r = await self.http.get(self.a.ollama_url.rstrip("/") + "/api/tags", timeout=3)
            return r.status_code == 200
        except httpx.HTTPError:
            return False
