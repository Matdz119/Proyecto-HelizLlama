import time
from contextlib import asynccontextmanager
from types import SimpleNamespace

import jwt
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.api.auth import Limitador
from app.dominio.modelos import Fragmento, Latencias, ModeloNoDisponible, Respuesta
from app.main import crear_app

CLAVE = "k" * 40
F = [Fragmento(i, 1, f"t{i}", .2, "Doc", "page", "", 9, "http://m/9") for i in (1, 2)]


def token(clave=CLAVE, alg="HS256", **cambios):
    ahora = int(time.time())
    c = {"iss": "moodle", "aud": "helizllama-orquestador", "sub": "5", "course_id": 41,
         "role": "student", "scope": "chat", "iat": ahora, "exp": ahora + 60, **cambios}
    return {"Authorization": "Bearer " + jwt.encode(
        {k: v for k, v in c.items() if v is not None}, clave, algorithm=alg)}


@pytest.fixture
def api():
    @asynccontextmanager
    async def ciclo(app):
        async def responder(q, p):
            if p == "falla": raise ModeloNoDisponible()
            return Respuesta("ok", "rag", "m", False, F, Latencias(10, 5, 100, 120), mensaje_id=3)
        async def si(*_): return True
        async def solicitar(*_): return 8, True
        async def estado(*_): return None
        s = app.state
        s.ajustes = SimpleNamespace(token_clave=SecretStr(CLAVE))
        s.rag = SimpleNamespace(responder=responder)
        s.bd = SimpleNamespace(valorar=si, disponible=si)
        s.ollama = SimpleNamespace(disponible=si)
        s.contenido = SimpleNamespace(curso=si)
        s.indexador = SimpleNamespace(solicitar=solicitar, estado=estado)
        s.limitador = Limitador(5)
        yield
    with TestClient(crear_app(ciclo)) as c:
        yield c


Q = {"course_id": 41, "question": "hola"}


@pytest.mark.parametrize("ruta", ["/v1/chat", "/v1/ask"])
def test_chat(api, ruta):
    r = api.post(ruta, json=Q, headers=token()); d = r.json()
    assert r.status_code == 200 and d["message_id"] == 3 and len(d["sources"]) == 1
    assert d["latency"] == {"embedding_ms": 10, "search_ms": 5, "retrieval_ms": 15,
                            "llm_ms": 100, "total_ms": 120}
    assert d["contexts"] is None


@pytest.mark.parametrize("cab", [
    {}, {"Authorization": "Bearer x"}, token("z" * 40), token(exp=int(time.time()) - 60),
    token(exp=int(time.time()) + 9999), token(role="admin"), token(aud="otro"), token(iss="otro"),
    token(sub="5 or 1"), token(course_id="41"), token(exp=None), token("", "none")])
def test_token_invalido(api, cab):
    assert api.post("/v1/chat", json=Q, headers=cab).status_code == 401


def test_permisos(api):
    assert api.post("/v1/chat", json={**Q, "course_id": 36}, headers=token()).status_code == 403
    assert api.post("/v1/chat", json=Q, headers=token(scope="index")).status_code == 403
    assert api.post("/v1/chat", json={**Q, "include_contexts": True}, headers=token()).status_code == 403
    d = api.post("/v1/chat", json={**Q, "include_contexts": True}, headers=token(role="manager")).json()
    assert d["contexts"] == ["t1", "t2"]
    i = {"course_id": 41}
    assert api.post("/v1/index", json=i, headers=token(scope="index")).status_code == 403
    r = api.post("/v1/index", json=i, headers=token(scope="index", role="editingteacher"))
    assert r.status_code == 202 and r.json() == {"job_id": 8, "status": "accepted"}
    assert api.get("/v1/index/1", headers=token(scope="index", role="manager")).status_code == 404


@pytest.mark.parametrize("c", [{**Q, "question": "  "}, {**Q, "question": "x" * 1001},
                               {**Q, "role": "manager"}, {"question": "x"}])
def test_entrada_invalida(api, c):
    assert api.post("/v1/chat", json=c, headers=token()).status_code == 422


def test_modelo_caido(api):
    assert api.post("/v1/chat", json={**Q, "question": "falla"}, headers=token()).status_code == 503


def test_limite_por_usuario(api):
    codigos = [api.post("/v1/chat", json=Q, headers=token()).status_code for _ in range(6)]
    assert codigos == [200] * 5 + [429]
    assert api.post("/v1/chat", json=Q, headers=token(sub="6")).status_code == 200


def test_valorar_y_salud(api):
    v = {"course_id": 41, "message_id": 3, "useful": True}
    assert api.post("/v1/feedback", json=v, headers=token(scope="feedback")).json() == {"saved": True}
    assert api.get("/health").json()["status"] == "ok" and api.get("/docs").status_code == 404
