#!/usr/bin/env bash
# Prueba integrada con un Ollama simulado. Ejecutar en la carpeta de compose.yml.
# Borra al final los contenedores y las conversaciones de prueba que crea.
set -uo pipefail
AQUI=$(realpath "$(dirname "$0")"); D=$(mktemp -d); chmod 755 "$D"
sql() { docker compose exec -T pgvector psql -qAt -v ON_ERROR_STOP=1 -U postgres -d helizllama "$@" </dev/null; }
limpiar() {
  [[ ${1:-} ]] && return
  docker rm -f ollama-simulado orq-prueba >/dev/null 2>&1
  salt=$(sed -n 's/^ORQ_HMAC_SALT=//p' .env)
  printf '%s' "$salt" | grep -q "'" || docker compose exec -T pgvector psql -qAt -U postgres -d helizllama <<SQL
DELETE FROM rag_dialogue.conversations WHERE user_hash IN
 (rag_security.anonymize_identifier('999999','$salt'), rag_security.anonymize_identifier('999998','$salt'));
SQL
  echo "conversaciones/mensajes despues: $(sql -c 'select (select count(*) from rag_dialogue.conversations),(select count(*) from rag_dialogue.messages)')"
  rm -rf "$D"
}
trap limpiar EXIT
echo "conversaciones/mensajes antes: $(sql -c 'select (select count(*) from rag_dialogue.conversations),(select count(*) from rag_dialogue.messages)')"
sql -c "select ch.embedding from rag_knowledge.document_chunks ch join rag_knowledge.course_documents d using (document_id) join rag_knowledge.index_versions v on v.version_id=d.version_id where ch.moodle_course_id=41 and v.index_status='active' order by chunk_id limit 1" > "$D/vector.json"
cp "$AQUI/ollama_simulado.py" "$D/"; chmod 644 "$D"/*
docker run -d --name ollama-simulado --network helizllama_default -v "$D":/datos:ro python:3.12-slim python /datos/ollama_simulado.py >/dev/null
docker compose run -d --name orq-prueba -e ORQ_OLLAMA_URL=http://ollama-simulado:11434 \
  -e HELIZ_OLLAMA=http://ollama-simulado:11434 orquestador >/dev/null 2>"$D/run.log" || cat "$D/run.log"
for i in $(seq 1 20); do docker exec orq-prueba python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/health')" 2>/dev/null && break; sleep 2; done
docker exec orq-prueba python tests/integracion/prueba.py; rc=$?
echo "== telemetria"; sql -c "select model_name, latency_ms, embedding_ms, search_ms, llm_ms, input_tokens, is_out_of_context from rag_dialogue.assistant_telemetry order by message_id desc limit 4"
echo "== registro"; docker logs orq-prueba 2>&1 | grep -iE "error|warn|traceback" | tail -n 15
exit $rc
