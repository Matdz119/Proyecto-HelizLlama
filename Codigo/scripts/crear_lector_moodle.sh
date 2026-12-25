#!/usr/bin/env bash
#
# Crea en MariaDB un usuario de SOLO LECTURA para el indexador de HelizLlama.
#
# El privilegio se concede tabla por tabla, no con un GRANT SELECT ON moodle.*,
# por dos razones:
#   1. Minimo privilegio demostrable: se puede enumerar exactamente que ve.
#   2. Deja fuera a proposito las tablas de personas y calificaciones
#      (user, user_enrolments, role_assignments, grade_*), que el asistente
#      no necesita para responder sobre contenidos del curso.
#
# Al final comprueba empiricamente que el usuario PUEDE leer y NO PUEDE escribir.
#
# Uso:  sudo ./crear_lector_moodle.sh
set -euo pipefail

CONFIG=/var/www/moodle/config.php
CRED=/home/helizllama/helizllama_lector_moodle.txt

if [[ $EUID -ne 0 ]]; then
    echo "Ejecutalo con sudo: sudo ./crear_lector_moodle.sh" >&2
    exit 1
fi

if [[ ! -r "$CONFIG" ]]; then
    echo "No encuentro $CONFIG" >&2
    exit 1
fi

# --- Datos de la base de Moodle, leidos del propio config.php ----------------

leer() {
    grep -oP "^\s*\\\$CFG->$1\s*=\s*'\K[^']*" "$CONFIG" | head -1
}

DBNAME=$(leer dbname)
PREFIX=$(leer prefix)
[[ -z "$PREFIX" ]] && PREFIX=mdl_

if [[ -z "$DBNAME" ]]; then
    echo "No pude leer dbname de config.php" >&2
    exit 1
fi

echo "Base de Moodle : $DBNAME"
echo "Prefijo tablas : $PREFIX"

systemctl is-active --quiet mariadb || {
    echo "MariaDB esta apagada. Levantala con: sudo systemctl start moodle" >&2
    exit 1
}

# --- Usuario y contrasena ----------------------------------------------------

RO_USER=heliz_reader
RO_PASS=$(openssl rand -base64 24 | tr -d '/+=' | head -c 24)

# --- Tablas que el indexador necesita ---------------------------------------
# Estructura del curso, contenidos y cronologia. Nada de identidades.

TABLAS=(
    # Estructura
    course course_categories course_sections course_modules course_format_options
    modules context
    # Contenidos indexables
    page resource url label book book_chapters
    forum forum_discussions forum_posts
    assign quiz lesson lesson_pages glossary glossary_entries wiki wiki_pages
    # Archivos adjuntos (metadatos + hash para localizar el fichero)
    files
    # Fechas para la cronologia
    event course_modules_completion
)

echo
echo "=== Creando usuario $RO_USER ==="

SQL=$(mktemp)
trap 'rm -f "$SQL"' EXIT

{
    echo "DROP USER IF EXISTS '${RO_USER}'@'localhost';"
    echo "CREATE USER '${RO_USER}'@'localhost' IDENTIFIED BY '${RO_PASS}';"
    # Sin GRANT ALL, sin GRANT OPTION, sin privilegios de nivel base.
    for t in "${TABLAS[@]}"; do
        echo "GRANT SELECT ON \`${DBNAME}\`.\`${PREFIX}${t}\` TO '${RO_USER}'@'localhost';"
    done
    echo "FLUSH PRIVILEGES;"
} > "$SQL"

# Las tablas que no existan (modulos no instalados) hacen fallar el GRANT.
# Se aplican una a una y se informa de las que se omiten, en vez de abortar.
OK=0; OMIT=0
while IFS= read -r linea; do
    if mysql --defaults-file=/etc/mysql/debian.cnf -e "$linea" 2>/dev/null; then
        OK=$((OK+1))
    else
        if [[ "$linea" == GRANT* ]]; then
            tabla=$(echo "$linea" | grep -oP '`[^`]+`\.`\K[^`]+')
            echo "  - omitida (no existe): $tabla"
            OMIT=$((OMIT+1))
        else
            echo "FALLO en: $linea" >&2
            exit 1
        fi
    fi
done < "$SQL"

echo "  sentencias aplicadas: $OK, tablas omitidas: $OMIT"

# --- Comprobacion empirica ---------------------------------------------------

echo
echo "=== Comprobando que es de solo lectura ==="

MYSQL_RO=(mysql -h 127.0.0.1 -u "$RO_USER" -p"$RO_PASS" "$DBNAME" -N -B)

echo -n "1. SELECT sobre cursos ....... "
if N=$("${MYSQL_RO[@]}" -e "SELECT COUNT(*) FROM ${PREFIX}course;" 2>&1); then
    echo "OK (${N} cursos visibles)"
else
    echo "FALLO"; echo "$N" >&2; exit 1
fi

echo -n "2. INSERT (debe fallar) ...... "
if OUT=$("${MYSQL_RO[@]}" -e "INSERT INTO ${PREFIX}course (fullname,shortname) VALUES ('x','x');" 2>&1); then
    echo "PELIGRO: el INSERT funciono. Revisa los GRANT." >&2
    exit 1
else
    echo "denegado correctamente"
fi

echo -n "3. UPDATE (debe fallar) ...... "
if OUT=$("${MYSQL_RO[@]}" -e "UPDATE ${PREFIX}course SET fullname='x' WHERE id=1;" 2>&1); then
    echo "PELIGRO: el UPDATE funciono. Revisa los GRANT." >&2
    exit 1
else
    echo "denegado correctamente"
fi

echo -n "4. DELETE (debe fallar) ...... "
if OUT=$("${MYSQL_RO[@]}" -e "DELETE FROM ${PREFIX}course WHERE id=999999;" 2>&1); then
    echo "PELIGRO: el DELETE funciono. Revisa los GRANT." >&2
    exit 1
else
    echo "denegado correctamente"
fi

echo -n "5. Tabla de usuarios (debe fallar) ... "
if OUT=$("${MYSQL_RO[@]}" -e "SELECT COUNT(*) FROM ${PREFIX}user;" 2>&1); then
    echo "AVISO: puede leer ${PREFIX}user. No deberia."
else
    echo "sin acceso, correcto"
fi

# --- Credenciales ------------------------------------------------------------

cat > "$CRED" <<EOF
# Lector de solo lectura de la base de Moodle (MariaDB)
# Generado el $(date '+%Y-%m-%d %H:%M')
#
# Este usuario SOLO tiene SELECT, y solo sobre las tablas de estructura y
# contenido. No puede escribir en Moodle bajo ninguna circunstancia, ni leer
# la tabla de usuarios ni las calificaciones.

MOODLE_DB_HOST=127.0.0.1
MOODLE_DB_PORT=3306
MOODLE_DB_NAME=${DBNAME}
MOODLE_DB_PREFIX=${PREFIX}
MOODLE_DB_USER=${RO_USER}
MOODLE_DB_PASS=${RO_PASS}
EOF

chown helizllama:helizllama "$CRED"
chmod 600 "$CRED"

echo
echo "=== Listo ==="
echo "Credenciales en: $CRED (modo 600)"
echo
echo "Prueba manual:"
echo "  mysql -h 127.0.0.1 -u $RO_USER -p'$RO_PASS' $DBNAME"
