# Contexto de construccion: la carpeta Codigo/.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/srv/indexador
WORKDIR /srv
COPY orquestador/requirements.txt orquestador/requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-dev.txt
COPY indexador/config.py indexador/docx_texto.py indexador/indexador.py indexador/moodle_ro.py indexador/rag.py indexador/
COPY orquestador/app app
COPY orquestador/tests tests
USER 10001:33
EXPOSE 8000
CMD ["uvicorn", "app.main:produccion", "--factory", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
