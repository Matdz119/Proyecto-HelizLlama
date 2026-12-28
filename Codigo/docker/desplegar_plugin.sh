#!/usr/bin/env bash
# Instala el plugin en el Moodle del contenedor. No toca la instalacion nativa.
#   ./desplegar_plugin.sh ruta/a/helizllama_deploy
set -euo pipefail
O=$(realpath "${1:?indica la carpeta helizllama_deploy}"); cd "$(dirname "$0")"
D=/var/www/moodle/public
en() { docker compose exec -T "$@" </dev/null; }
while IFS= read -r f; do php -l "$f" >/dev/null || { echo "Error de sintaxis: $f"; exit 1; }; done < <(find "$O" -name '*.php')
for t in local blocks; do
  docker compose cp "$O/$t/helizllama/." "moodle:$D/$t/helizllama/" 2>/dev/null
  en moodle chown -R www-data:www-data "$D/$t/helizllama"
done
en -u www-data moodle php admin/cli/upgrade.php --non-interactive | tail -n 3
en -u www-data moodle php admin/cli/purge_caches.php
echo "PLUGIN DESPLEGADO"
