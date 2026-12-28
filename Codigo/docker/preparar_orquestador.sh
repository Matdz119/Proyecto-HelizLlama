#!/usr/bin/env bash
# Prepara las bases en contenedor para el orquestador. Se puede repetir.
#   ./preparar_orquestador.sh credenciales_pg credenciales_lector
set -euo pipefail
PG=$(realpath "$1"); MY=$(realpath "$2"); cd "$(dirname "$0")"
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
# El lector de Moodle solo ve vistas sin datos personales.
my() { docker compose exec -T moodle-db sh -c 'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" exec mariadb -uroot'; }
clave=$(sed -n 's/^MOODLE_LECTOR_PASS=//p' .env)
[[ "$clave" != *[\'\\]* ]] || { echo "La clave del lector tiene caracteres no admitidos"; exit 1; }
printf "CREATE USER IF NOT EXISTS 'heliz_reader'@'%%' IDENTIFIED BY '%s';\n" "$clave" | my
my < sql/08_vistas_lectura_moodle.sql
echo "PREPARADO"
