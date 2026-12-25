# Código de HelizLlama

| Carpeta | Contenido |
|---|---|
| `helizllama_deploy/` | Plugins de Moodle: `local/helizllama` (servicio RAG) y `blocks/helizllama` (interfaz de chat) |
| `indexador/` | Indexador en Python y servidor MCP |
| `sql/` | Migraciones y permisos de PostgreSQL |
| `docker/` | Moodle, MariaDB y PostgreSQL con pgvector en contenedores |
| `scripts/` | Despliegue del plugin y creación del usuario de solo lectura de Moodle |

Las direcciones y rutas del repositorio son de ejemplo (`127.0.0.1`, `/home/helizllama`). Al instalar, ajústelas:

- `HELIZ_OLLAMA`: dirección del servidor Ollama.
- `HELIZ_WWWROOT`: dirección del sitio Moodle.
- `HELIZ_CRED_PG` y `HELIZ_CRED_MOODLE`: archivos de credenciales, que nunca se suben al repositorio.
- En el plugin, la dirección de Ollama se cambia en la página de ajustes de Moodle.
- En los lanzadores y scripts de shell, la ruta `/home/helizllama` se edita a mano.

## Contenedores

Los puertos se publican solo en `127.0.0.1`: Moodle en el 8081 y PostgreSQL en el 5433.

```bash
cd Codigo/docker
cp .env.example .env && chmod 600 .env   # completar las claves
docker compose build moodle
./cargar_datos.sh /ruta/al/respaldo      # solo la primera vez
docker compose up -d
./verificar_datos.sh /ruta/credenciales  # aislamiento entre cursos
```

Para apagarlos: `docker compose stop`. Con `docker compose down -v` se borran los datos.
