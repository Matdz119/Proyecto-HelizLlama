#!/usr/bin/env bash
# Carga un respaldo en los contenedores. No toca la instalacion nativa.
#   ./cargar_datos.sh /ruta/al/respaldo
# Se detiene si los contenedores ya tienen datos.
set -euo pipefail
B=$(realpath "${1:?indica la carpeta del respaldo}"); cd "$(dirname "$0")"
docker compose up -d --wait pgvector moodle-db
pg() { docker compose exec -T pgvector psql -v ON_ERROR_STOP=1 -qAt -U postgres -d helizllama "$@"; }
my() { docker compose exec -T moodle-db sh -c 'MYSQL_PWD="$MARIADB_ROOT_PASSWORD" exec mariadb -uroot "$@"' sh "$@"; }

[[ $(pg -c "select count(*) from pg_namespace where nspname like 'rag_%'") == 0 ]] || { echo "PostgreSQL ya tiene datos"; exit 1; }
[[ $(my -N -e "select count(*) from information_schema.tables where table_schema='moodle'") == 0 ]] || { echo "MariaDB ya tiene datos"; exit 1; }

echo ">> PostgreSQL"
grep -E '^(CREATE|ALTER) ROLE' "$B/postgres-roles.sql" | grep -vE 'ROLE postgres[ ;]' | pg
docker compose exec -T pgvector pg_restore --exit-on-error -U postgres -d helizllama < "$B/postgres-helizllama.dump"
pg < sql/06_rls_falla_cerrado.sql
pg -c "analyze" 

echo ">> MariaDB"
gunzip -c "$B/mariadb-moodle.sql.gz" | my moodle

echo ">> Archivos de Moodle"
docker run --rm -v helizllama_moodle_codigo:/d/moodle -v helizllama_moodle_datos:/d/moodledata -v "$B":/b:ro \
  php:8.3-apache sh -c 'set -e; for f in moodle-codigo moodledata moodledata-secret; do tar -xzf /b/$f.tar.gz -C /d; done
    rm -f /d/moodle/config.php; touch /d/moodle/config.php
    mkdir -p /d/moodledata/cache /d/moodledata/localcache /d/moodledata/temp /d/moodledata/sessions
    chown -R www-data:www-data /d/moodledata /d/moodle'
echo "CARGA COMPLETA"
