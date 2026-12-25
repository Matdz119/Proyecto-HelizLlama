"""Token firmado por Moodle: quien es, en que curso, con que rol y para que."""
from __future__ import annotations

import time
from collections import deque

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from ..dominio.modelos import Identidad, Rol

EMISOR, AUDIENCIA = "moodle", "helizllama-orquestador"
VIDA_MAX = 300  # segundos
_bearer = HTTPBearer(auto_error=False)


def verificar(token: str, clave: str, alcance: str) -> Identidad:
    try:
        c = jwt.decode(token, clave, algorithms=["HS256"], issuer=EMISOR, audience=AUDIENCIA,
                       leeway=10, options={"require": ["exp", "iat", "sub", "iss", "aud"]})
        if int(c["exp"]) - int(c["iat"]) > VIDA_MAX:
            raise ValueError("vida excesiva")
        curso, usuario = c["course_id"], c["sub"]
        if type(curso) is not int or curso <= 0 or not usuario.isdigit():
            raise ValueError("datos invalidos")
        quien = Identidad(usuario, curso, Rol(c["role"]))
    except (jwt.InvalidTokenError, KeyError, ValueError, TypeError) as e:
        raise HTTPException(401, "token no válido", {"WWW-Authenticate": "Bearer"}) from e
    if c.get("scope") != alcance:
        raise HTTPException(403, "el token no permite esta operación")
    return quien


def requiere(alcance: str):
    async def dependencia(request: Request,
                          cred: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> Identidad:
        if cred is None:
            raise HTTPException(401, "falta el token", {"WWW-Authenticate": "Bearer"})
        clave = request.app.state.ajustes.token_clave.get_secret_value()
        return verificar(cred.credentials, clave, alcance)
    return dependencia


def mismo_curso(quien: Identidad, curso_id: int) -> None:
    if quien.curso_id != curso_id:
        raise HTTPException(403, "el token es de otro curso")


class Limitador:
    """Peticiones por usuario en una ventana deslizante de 60 segundos."""

    def __init__(self, maximo: int, reloj=time.monotonic) -> None:
        self.maximo, self.reloj = maximo, reloj
        self._marcas: dict[str, deque[float]] = {}

    def comprobar(self, usuario: str) -> None:
        ahora = self.reloj()
        if len(self._marcas) > 5000:
            self._marcas = {u: m for u, m in self._marcas.items() if m and ahora - m[-1] < 60}
        marcas = self._marcas.setdefault(usuario, deque())
        while marcas and ahora - marcas[0] >= 60:
            marcas.popleft()
        if len(marcas) >= self.maximo:
            raise HTTPException(429, "demasiadas peticiones", {"Retry-After": "60"})
        marcas.append(ahora)
