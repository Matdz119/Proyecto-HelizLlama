#!/usr/bin/env bash
#
# Prepara el entorno del servidor MCP de HelizLlama.
#
# No necesita sudo: todo vive en un entorno virtual dentro de la carpeta del
# proyecto. Ubuntu 24.04 marca su Python como "externally managed", asi que
# instalar con pip fuera de un venv fallaria de todas formas.
#
# Uso:  ./instalar.sh
set -euo pipefail

cd "$(dirname "$0")"
DIR=$(pwd)
VENV="${DIR}/venv"

echo "=== Entorno virtual ==="
if [[ ! -d "$VENV" ]]; then
    python3 -m venv "$VENV"
    echo "  creado en $VENV"
else
    echo "  ya existe"
fi

"${VENV}/bin/pip" install --quiet --upgrade pip
echo "=== Dependencias ==="
"${VENV}/bin/pip" install --quiet -r requirements.txt
"${VENV}/bin/pip" list --format=freeze | grep -iE "^(mcp|psycopg2|pymysql|requests)" | sed 's/^/  /'

echo
echo "=== Lanzadores ==="
# Se crean antes de las comprobaciones: si falta una credencial el entorno
# queda igualmente usable, y basta con volver a ejecutar esto.
cat > "${DIR}/mcp-servidor" <<EOF
#!/usr/bin/env bash
# Lanza el servidor MCP (transporte stdio). Lo ejecuta el cliente, no tu.
cd "${DIR}"
exec "${VENV}/bin/python" servidor_mcp.py "\$@"
EOF

cat > "${DIR}/indexar" <<EOF
#!/usr/bin/env bash
cd "${DIR}"
exec "${VENV}/bin/python" indexador.py "\$@"
EOF

cat > "${DIR}/probar" <<EOF
#!/usr/bin/env bash
cd "${DIR}"
exec "${VENV}/bin/python" prueba_rag.py "\$@"
EOF

chmod +x "${DIR}/mcp-servidor" "${DIR}/indexar" "${DIR}/probar"
echo "  mcp-servidor, indexar, probar"

echo
echo "=== Credenciales ==="
FALTA=0
for f in /home/helizllama/helizllama_db_credenciales.txt \
         /home/helizllama/helizllama_lector_moodle.txt; do
    if [[ -r "$f" ]]; then
        echo "  OK      $f"
    else
        echo "  FALTA   $f"
        FALTA=1
    fi
done

echo
echo "=== Acceso a los ficheros de Moodle ==="
# moodledata pertenece a www-data. Sin pertenecer al grupo, el indexador no
# puede leer los adjuntos: indexara el resto y lo avisara por cada fichero.
MOODLEDATA=${HELIZ_MOODLEDATA:-/var/moodledata}
if [[ -d "$MOODLEDATA" ]]; then
    if [[ -r "$MOODLEDATA/filedir" ]]; then
        echo "  OK - puedo leer $MOODLEDATA/filedir"
    else
        echo "  AVISO - sin permiso de lectura en $MOODLEDATA/filedir"
        echo "          Los adjuntos no se indexaran. Para habilitarlo:"
        echo "            sudo usermod -aG www-data $USER"
        echo "          (y volver a entrar por SSH para que surta efecto)"
    fi
else
    echo "  AVISO - no encuentro $MOODLEDATA"
    echo "          Ajusta HELIZ_MOODLEDATA si esta en otra ruta."
fi

echo "=== Comprobacion ==="
# No importa config.py aqui: ese modulo exige las credenciales y lo que se
# quiere comprobar es que el servidor MCP carga y expone sus herramientas.
if "${VENV}/bin/python" -c "
import asyncio, inspect
import servidor_mcp
print('  modulos importados sin errores')
res = servidor_mcp.mcp.list_tools()
if inspect.isawaitable(res):
    res = asyncio.run(res)
print(f'  herramientas MCP expuestas ({len(res)}):')
for t in res:
    print('    -', t.name)
" 2>&1; then
    :
else
    echo "  Fallo al cargar el servidor. Revisa el error de arriba." >&2
    exit 1
fi

if [[ $FALTA -eq 1 ]]; then
    cat <<'EOF'

=== Falta un paso ===

No encuentro el fichero de credenciales del lector de Moodle. El entorno ya
esta instalado, pero hasta crearlo las herramientas no podran leer Moodle:

    cd /home/helizllama
    sudo ./crear_lector_moodle.sh
    cd helizllama_mcp && ./instalar.sh

EOF
    exit 0
fi

cat <<EOF

=== Listo ===

1. Comprueba las tres dependencias:
     ./probar --diagnostico

2. Indexa los cursos de prueba (necesita PostgreSQL y MariaDB encendidos):
     sudo systemctl start moodle helizllama-db
     ./indexar --listar
     ./indexar --todos

3. Prueba la recuperacion:
     ./probar --curso BDA-2026 --pregunta "cuanto penaliza un atraso?" --responder

4. Para conectarlo a OpenClaw, anade a ~/.openclaw/openclaw.json:

   "mcp": {
     "servers": {
       "heliz": {
         "command": "${DIR}/mcp-servidor",
         "toolFilter": {
           "include": ["listar_cursos", "estado_indice", "documentos_del_curso",
                       "buscar_en_curso", "cronologia_curso",
                       "contenido_actividad", "verificar_solo_lectura",
                       "diagnostico"]
         }
       }
     }
   }

   Luego:  openclaw config validate && openclaw gateway restart
           openclaw mcp status --verbose

   OJO: las claves allowed_tools / blocked_tools / allowedTools pasan la
   validacion pero OpenClaw las IGNORA en silencio, dejando todo expuesto.
   La unica que funciona es toolFilter.
EOF
