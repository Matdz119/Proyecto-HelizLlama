"""Configuracion por variables de entorno. Si falta un secreto, no arranca."""
from __future__ import annotations

from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Ajustes(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ORQ_", extra="ignore")

    # Clave compartida con el plugin para firmar los tokens (HS256).
    token_clave: SecretStr = Field(min_length=32)
    hmac_salt: SecretStr = Field(min_length=16)
    crypto_key: SecretStr = Field(min_length=16)

    pg_host: str = "pgvector"
    pg_port: int = 5432
    pg_db: str = "helizllama"
    pg_usuario: str = "heliz_assistant_svc"
    pg_clave: SecretStr

    ollama_url: str = "http://127.0.0.1:11434"
    modelo_chat: str = "helizllama:latest"
    modelo_embed: str = "bge-m3:latest"
    dim_embed: int = 1024
    embed_timeout: float = 60
    chat_timeout: float = 120
    temperatura: float = 0.2
    top_p: float = 0.9
    max_tokens: int = 500
    num_ctx: int = 8192
    # La GPU atiende una generacion a la vez; el resto espera en cola.
    concurrencia: int = Field(1, ge=1)
    cola_max: int = Field(8, ge=1)

    k: int = Field(5, ge=1, le=20)
    # Distancia coseno maxima. 0.65 equivale a similitud 0.35 o mayor.
    distancia_max: float = Field(0.65, gt=0, le=2)

    moodle_wwwroot: str = "http://localhost:8081"
    zona_horaria: str = "America/Guayaquil"
    peticiones_minuto: int = Field(20, ge=1)
    docs: bool = False


@lru_cache
def ajustes() -> Ajustes:
    return Ajustes()
