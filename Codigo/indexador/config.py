"""
Configuracion de HelizLlama: lee los dos ficheros de credenciales que ya
existen en la laptop y no guarda ningun secreto en el codigo.

  /home/helizllama/helizllama_db_credenciales.txt   -> PostgreSQL + pgvector
  /home/helizllama/helizllama_lector_moodle.txt     -> MariaDB de solo lectura
"""

from __future__ import annotations

import os
import re
from pathlib import Path

CRED_PG = Path(os.environ.get(
    "HELIZ_CRED_PG", "/home/helizllama/helizllama_db_credenciales.txt"))
CRED_MOODLE = Path(os.environ.get(
    "HELIZ_CRED_MOODLE", "/home/helizllama/helizllama_lector_moodle.txt"))

# MagicDNS de Tailscale sobre HTTPS, igual que el ajuste del plugin. Con la IP
# CGNAT y el puerto 11434 el indexador funcionaba, pero el plugin no: el filtro
# anti-SSRF de Moodle solo permite los puertos 443 y 80. Se usa aqui la misma
# URL para que los dos lados fallen o funcionen juntos y no haya que depurar
# dos caminos distintos.
OLLAMA_URL = os.environ.get("HELIZ_OLLAMA", "http://127.0.0.1:11434")
MODELO_EMBED = os.environ.get("HELIZ_MODELO_EMBED", "bge-m3:latest")
MODELO_CHAT = os.environ.get("HELIZ_MODELO_CHAT", "mistral:latest")
DIM_EMBED = 1024

# Fragmentacion. En caracteres, no en tokens: es aproximado a proposito, pero
# es reproducible y no arrastra un tokenizador como dependencia.
# ~1800 caracteres se acercan a los 512 tokens de la guia de laboratorio.
CHUNK_CHARS = 1800
CHUNK_SOLAPE = 220


def _leer_env(ruta: Path) -> dict[str, str]:
    """Parsea un fichero de tipo CLAVE=valor, ignorando comentarios."""
    if not ruta.exists():
        raise FileNotFoundError(
            f"No encuentro {ruta}. "
            "Ejecuta primero los scripts que generan las credenciales."
        )
    datos: dict[str, str] = {}
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, _, valor = linea.partition("=")
        datos[clave.strip()] = valor.strip().strip("'\"")
    return datos


def _credenciales(ruta: Path, claves: tuple[str, ...]) -> dict[str, str]:
    """Lee el fichero, o HELIZ_<CLAVE> del entorno si HELIZ_CRED_ENTORNO=1."""
    if os.environ.get("HELIZ_CRED_ENTORNO") != "1":
        return _leer_env(ruta)
    return {k: v for k in claves if (v := os.environ.get(f"HELIZ_{k}"))}


class Config:
    def __init__(self) -> None:
        # En el contenedor las credenciales llegan por variables de entorno y
        # los ficheros no existen; en la instalacion nativa es al reves.
        pg = _credenciales(CRED_PG, ("DB_HOST", "DB_PORT", "DB_NAME",
                                     "ASSISTANT_PASS", "INGESTOR_PASS"))
        mo = _credenciales(CRED_MOODLE, ("MOODLE_DB_HOST", "MOODLE_DB_PORT",
                                         "MOODLE_DB_NAME", "MOODLE_DB_PREFIX",
                                         "MOODLE_DB_USER", "MOODLE_DB_PASS"))

        # --- PostgreSQL ---
        self.pg_host = pg.get("DB_HOST", "127.0.0.1")
        self.pg_port = int(pg.get("DB_PORT", "5432"))
        self.pg_db = pg.get("DB_NAME", "helizllama")

        # Dos roles distintos a proposito: el servidor MCP solo lee, el
        # indexador escribe. Ni uno usa las credenciales del otro.
        self.pg_lector_user = "heliz_assistant_svc"
        self.pg_lector_pass = pg.get("ASSISTANT_PASS", "")
        self.pg_escritor_user = "heliz_ingestor_svc"
        self.pg_escritor_pass = pg.get("INGESTOR_PASS", "")

        if not self.pg_lector_pass:
            raise RuntimeError("Falta ASSISTANT_PASS en el fichero de credenciales.")

        # --- MariaDB (solo lectura) ---
        self.my_host = mo.get("MOODLE_DB_HOST", "127.0.0.1")
        self.my_port = int(mo.get("MOODLE_DB_PORT", "3306"))
        self.my_db = mo.get("MOODLE_DB_NAME", "moodle")
        self.my_prefix = mo.get("MOODLE_DB_PREFIX", "mdl_")
        self.my_user = mo.get("MOODLE_DB_USER", "heliz_reader")
        self.my_pass = mo.get("MOODLE_DB_PASS", "")

        if not self.my_pass:
            raise RuntimeError("Falta MOODLE_DB_PASS en el fichero de credenciales.")

        # Ver docker/sql/08_vistas_lectura_moodle.sql.
        self.moodle_vistas = os.environ.get("HELIZ_MOODLE_VISTAS") == "1"

        # Donde viven los ficheros subidos a Moodle.
        self.moodledata = os.environ.get("HELIZ_MOODLEDATA", "/var/www/moodledata")

        # Para construir las URLs de origen de cada documento. La fuente de
        # verdad es el wwwroot de Moodle: cualquier otro valor produce enlaces
        # a un host que el usuario puede no alcanzar (fue el caso de la IP de
        # la LAN cuando se entra por Tailscale). config.php es 640
        # www-data:www-data y helizllama esta en el grupo www-data, asi que se lee
        # sin sudo. El valor fijo queda solo como ultimo recurso.
        self.moodle_config = os.environ.get(
            "HELIZ_MOODLE_CONFIG", "/var/www/moodle/config.php")
        self.wwwroot = (
            os.environ.get("HELIZ_WWWROOT")
            or self._wwwroot_de_moodle(self.moodle_config)
            or "http://localhost:8080"
        ).rstrip("/")

        self.ollama = OLLAMA_URL.rstrip("/")
        self.modelo_embed = MODELO_EMBED
        self.modelo_chat = MODELO_CHAT

    @staticmethod
    def _wwwroot_de_moodle(ruta: str) -> str | None:
        """Devuelve $CFG->wwwroot leido de config.php, o None si no se puede.

        No importa fallar: el llamante tiene alternativas. Se ignora cualquier
        linea comentada para no coger un wwwroot antiguo que siga en el
        fichero.
        """
        try:
            with open(ruta, "r", encoding="utf-8", errors="replace") as fich:
                texto = fich.read()
        except OSError:
            return None
        patron = re.compile(
            r"""^\s*\$CFG->wwwroot\s*=\s*['"]([^'"]+)['"]\s*;""", re.M)
        encontrado = None
        for m in patron.finditer(texto):
            encontrado = m.group(1)
        return encontrado


_cfg: Config | None = None


def cfg() -> Config:
    global _cfg
    if _cfg is None:
        _cfg = Config()
    return _cfg
