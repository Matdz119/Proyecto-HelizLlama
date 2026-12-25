#!/usr/bin/env bash
# Prepara las bases en contenedor para el orquestador. Se puede repetir.
#   ./preparar_orquestador.sh credenciales_pg credenciales_lector permisos_mariadb.sql
set -euo pipefail
PG=$(realpath "$1"); MY=$(realpath "$2"); PERM=$(realpath "$3"); cd "$(dirname "$0")"
v() { sed -nE "s/^$2=//p" "$1" | tr -d "'\"\r" | head -n 1; }
poner() { grep -q "^$1=" .env || printf '%s=%s\n' "$1" "$2" >> .env; }
umask 077
poner ORQ_TOKEN_CLAVE "$(openssl rand -hex 32)"
poner ORQ_HMAC_SALT "$(v "$PG" HMAC_SALT)"
poner ORQ_CRYPTO_KEY "$(v "$PG" CRYPTO_KEY)"
poner ORQ_PG_CLAVE "$(v "$PG" ASSISTANT_PASS)"
poner INGESTOR_PASS "$(v "$PG" INGESTOR_PASS)"
poner MOODLE_LECTOR_PASS "$(v "$MY" MOODLE_DB_PASS)"

docker compose exec -T pgvector psql -q -U postgres -d helizllama < sql/07_latencia_por_etapa.sql
# Los mismos permisos de lectura que en la instalacion nativa, tabla por tabla.
grep heliz_reader "$PERM" | sed -E 's/`heliz_reader`@`localhost`/`heliz_reader`@`%`/; s/;?[[:space:]]*$/;/' |
  docker compose exec -T moodle-db sh -c 'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" exec mariadb -uroot moodle'
echo "PREPARADO"
