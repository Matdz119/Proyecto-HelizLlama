#!/usr/bin/env bash
# Instala local_helizllama y block_helizllama en el Moodle 5.3 de /var/www/moodle.
# En Moodle 5.x el codigo de plugins vive bajo public/.
set -euo pipefail

MOODLE_DIR=/var/www/moodle
WEBROOT="${MOODLE_DIR}/public"
STAGE=/home/helizllama/helizllama_deploy

# Con `php -r`, argv[0] no es una ruta, asi que Moodle hace chdir(".")
# sobre el directorio heredado. Si ese directorio es /home/helizllama (750),
# www-data no puede entrar y PHP avisa "chdir(): Permission denied".
# Situarse en un directorio que www-data si pueda leer lo evita.
cd "${MOODLE_DIR}"

for p in "${STAGE}/local/helizllama" "${STAGE}/blocks/helizllama"; do
  [ -d "$p" ] || { echo "Falta ${p}. Vuelve a subir los archivos."; exit 1; }
done

echo ">> Copiando plugins a ${WEBROOT}..."
sudo rm -rf "${WEBROOT}/local/helizllama" "${WEBROOT}/blocks/helizllama"
sudo cp -r "${STAGE}/local/helizllama"  "${WEBROOT}/local/helizllama"
sudo cp -r "${STAGE}/blocks/helizllama" "${WEBROOT}/blocks/helizllama"

echo ">> Ajustando dueno y permisos..."
sudo chown -R www-data:www-data "${WEBROOT}/local/helizllama" "${WEBROOT}/blocks/helizllama"
sudo find "${WEBROOT}/local/helizllama" "${WEBROOT}/blocks/helizllama" -type d -exec chmod 755 {} \;
sudo find "${WEBROOT}/local/helizllama" "${WEBROOT}/blocks/helizllama" -type f -exec chmod 644 {} \;

echo ">> Asegurando que MariaDB este arriba para el upgrade..."
sudo systemctl start mariadb

echo ">> Corriendo el upgrade de Moodle (registra los plugins nuevos)..."
sudo -u www-data /usr/bin/php8.3 -d max_input_vars=5000 -d memory_limit=512M \
  "${MOODLE_DIR}/admin/cli/upgrade.php" --non-interactive --allow-unstable

echo ">> Purgando caches..."
sudo -u www-data /usr/bin/php8.3 "${MOODLE_DIR}/admin/cli/purge_caches.php"

echo ""
echo "========================================================"
echo " Plugins instalados:"
sudo -u www-data /usr/bin/php8.3 -r '
define("CLI_SCRIPT", true);
require("/var/www/moodle/public/config.php");
foreach (["local_helizllama", "block_helizllama"] as $c) {
    $v = get_config($c, "version");
    echo "  $c => " . ($v ? $v : "NO REGISTRADO") . "\n";
}
'
echo "========================================================"
echo " Ahora en el navegador: entra a un curso > Modo edicion >"
echo " Agregar un bloque > \"Asistente HelizLlama\"."
echo "========================================================"
