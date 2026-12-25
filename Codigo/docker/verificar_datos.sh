#!/usr/bin/env bash
# Comprueba el aislamiento por curso con el rol real del asistente.
# Uso: ./verificar_datos.sh archivo_de_credenciales
set -euo pipefail
cd "$(dirname "$0")"
clave=$(sed -nE 's/^ASSISTANT_PASS=//p' "${1:?indica el archivo de credenciales}" | tr -d "'\"\r")
super() { docker compose exec -T pgvector psql -qAt -U postgres -d helizllama -c "$1"; }
asis() { docker compose exec -T -e PGPASSWORD="$clave" pgvector psql -qAt -h 127.0.0.1 -U heliz_assistant_svc -d helizllama -c "$1"; }
mal=0; ok() { if [[ "$2" == "$3" ]]; then echo "OK    $1 ($2)"; else echo "FALLA $1: obtuve '$2', esperaba '$3'"; mal=1; fi; }
T=rag_knowledge.document_chunks
ok "sin curso no devuelve fragmentos" "$(asis "select count(*) from $T")" 0
ok "curso vacio no devuelve fragmentos" "$(asis "set app.current_course_id=''; select count(*) from $T")" 0
ok "sin curso no devuelve conversaciones" "$(asis "select count(*) from rag_dialogue.conversations")" 0
for c in $(super "select distinct moodle_course_id from $T order by 1"); do
  ok "curso $c ve solo lo suyo" "$(asis "set app.current_course_id='$c'; select count(*)||'/'||count(*) filter (where moodle_course_id<>$c) from $T")" \
     "$(super "select count(*)||'/0' from $T where moodle_course_id=$c")"
done
c=$(super "select moodle_course_id from $T where embedding is not null limit 1")
ok "la busqueda vectorial encuentra el propio fragmento" "$(asis "set app.current_course_id='$c'; with q as (select chunk_id, embedding from $T where embedding is not null order by chunk_id limit 1) select round((min(d.embedding <=> q.embedding))::numeric,4) from $T d, q")" 0.0000
exit $mal
