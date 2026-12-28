# Código de HelizLlama

| Carpeta | Contenido |
|---|---|
| `helizllama_deploy/` | Plugins de Moodle: `local/helizllama` (servicio RAG) y `blocks/helizllama` (interfaz de chat) |
| `indexador/` | Indexador en Python y servidor MCP |
| `orquestador/` | Servicio FastAPI con arquitectura hexagonal: chat, indexación y valoraciones |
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

## Orquestador

Escucha en `127.0.0.1:8090`. El dominio (`app/dominio`) no depende de FastAPI, PostgreSQL ni Ollama: habla con ellos mediante puertos que implementan los adaptadores (`app/adaptadores`).

| Ruta | Uso | Alcance del token |
|---|---|---|
| `GET /health` | Estado de la base y de Ollama | sin token |
| `POST /v1/chat` (o `/v1/ask`) | Preguntar sobre un curso | `chat` |
| `POST /v1/feedback` | Valorar una respuesta propia | `feedback` |
| `POST /v1/index` | Reindexar un curso (docente o gestor) | `index` |
| `GET /v1/index/{job_id}` | Estado de una indexación | `index` |

El token es un JWT HS256 que firma Moodle con `iss`, `aud`, `sub`, `course_id`, `role`, `scope`, `iat` y `exp`, y dura como máximo 5 minutos.

```bash
cd Codigo/docker
./preparar_orquestador.sh credenciales_pg credenciales_lector
docker compose build orquestador && docker compose up -d orquestador

# Pruebas
docker compose run --rm --no-deps orquestador python -m pytest -q -p no:cacheprovider tests/test_guardrails.py tests/test_servicio.py tests/test_api.py tests/test_docx.py
bash ../orquestador/tests/integracion/correr.sh   # usa un Ollama simulado
```

## Conectar el plugin

```bash
./desplegar_plugin.sh ../helizllama_deploy
```

En *Administración del sitio → Extensiones → Extensiones locales → HelizLlama*, el ajuste **Modo** elige entre *Directo* (el plugin hace todo) y *Orquestador FastAPI*. Si el orquestador no responde, el chat usa las respuestas fijas.

## Actualización del material

Funciona en el modo *Orquestador FastAPI* y solo en los cursos que tienen el bloque del asistente. Un índice nuevo reemplaza al anterior cuando está completo.

| Cuándo | Cómo |
|---|---|
| El docente pulsa **Actualizar material del asistente** | `blocks/helizllama/indexar.php` |
| Se crea, edita, oculta o borra contenido | `db/events.php` encola el curso y espera 60 s para agrupar cambios |
| Cada día, a las 3 | `classes/task/conciliar.php` revisa todos los cursos |

Las dos formas automáticas necesitan el servicio `moodle-cron` y solo crean un índice nuevo si algo cambió. Se leen páginas, etiquetas, foros, libros, tareas, carpetas, PDF y Word (`.docx`). El indexador consulta Moodle mediante las vistas de `sql/08_vistas_lectura_moodle.sql`, que no incluyen datos personales.
