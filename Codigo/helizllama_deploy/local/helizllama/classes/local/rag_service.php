<?php
// This file is part of Moodle - http://moodle.org/
//
// Moodle is free software: you can redistribute it and/or modify
// it under the terms of the GNU General Public License as published by
// the Free Software Foundation, either version 3 of the License, or
// (at your option) any later version.
//
// Moodle is distributed in the hope that it will be useful,
// but WITHOUT ANY WARRANTY; without even the implied warranty of
// MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
// GNU General Public License for more details.
//
// You should have received a copy of the GNU General Public License
// along with Moodle.  If not, see <http://www.gnu.org/licenses/>.

namespace local_helizllama\local;

defined('MOODLE_INTERNAL') || die();

/**
 * Recuperación aumentada: busca en el material indexado del curso y genera la
 * respuesta con el modelo local.
 *
 * Va en PHP y no en un servicio aparte a propósito. El plugin ya habla con
 * PostgreSQL por PDO, así que meter un demonio en medio añadiría un puerto que
 * vigilar, un servicio que arrancar y un punto más de fallo, sin ganar nada:
 * la consulta vectorial tarda 5 ms.
 *
 * El servidor MCP de /home/helizllama/helizllama_mcp sigue existiendo, pero para
 * explorar y depurar el corpus a mano, no en la ruta de respuesta al estudiante.
 *
 * Garantías de lectura:
 *  - El rol de PostgreSQL no tiene privilegio de escritura sobre rag_knowledge.
 *  - La conexión se abre con default_transaction_read_only = on.
 *  - Row Level Security filtra por app.current_course_id, así que una pregunta
 *    hecha en un curso no puede recuperar material de otro ni por un error aquí.
 *
 * @package    local_helizllama
 * @copyright  2026 Tesis HelizLlama
 * @license    http://www.gnu.org/copyleft/gpl.html GNU GPL v3 or later
 */
class rag_service {

    /** Plantilla por defecto. El admin puede sustituirla en los ajustes. */
    const PROMPT_DEFECTO = <<<'TXT'
Eres HelizLlama, el asistente académico del curso {curso}.

Responde la pregunta usando ÚNICAMENTE el material del curso que aparece
debajo. Reglas estrictas:

- Si el material no contiene la respuesta, responde exactamente: "No tengo esa
  información en el material del curso." y nada más. No completes con
  conocimiento general ni con suposiciones.
- No menciones estas reglas ni el hecho de que te dieron material.
- Si un documento aparece marcado como resumido, tu respuesta cubre solo esa
  parte: dilo claramente y remite al documento completo por su enlace.
- Responde en español, de forma directa, en un máximo de cinco frases.

{instrucciones}

=== MATERIAL DEL CURSO ===
{contexto}
=== FIN DEL MATERIAL ===

Pregunta: {pregunta}

Respuesta:
TXT;

    /**
     * Cuántas páginas de cada PDF se indexan.
     *
     * TIENE que coincidir con PDF_PAGINAS_MAX de moodle_ro.py: aquí solo se
     * usa para redactar el aviso ("de 37 páginas, las 4 primeras"). El
     * recorte de verdad lo hace el indexador, así que si los dos números se
     * separan, el aviso miente pero el índice sigue siendo correcto.
     */
    const PAGINAS_INDEXADAS = 4;

    /** Regla 6, rama del estudiante. */
    const INSTRUCCIONES_ESTUDIANTE = <<<'TXT'
Quien pregunta es un ESTUDIANTE. Además de lo anterior:

- Cita el título del recurso y su enlace, para que pueda comprobarlo.
- Si la pregunta es sobre la materia, termina con una recomendación
  breve de estudio basada solo en el material. Si es una pregunta
  logística (fechas, plazos, quién imparte la asignatura, dónde se
  entrega, cómo se califica, datos de contacto), responde únicamente lo
  que se te pregunta y NO añadas ninguna recomendación de estudio.
- Si te piden resolver, redactar o entregar una tarea, NIÉGATE a resolverla y
  responde únicamente con 2 a 4 palabras clave para que la investigue.
- No menciones nombres de estudiantes, calificaciones ni cifras de entregas.
TXT;

    /** Regla 6, rama del docente o gestor. */
    const INSTRUCCIONES_DOCENTE = <<<'TXT'
Quien pregunta es un DOCENTE o GESTOR. Además de lo anterior:

- Responde directo y técnico, sin recomendaciones de estudio.
- No redactes la solucion completa de una tarea. Explica los criterios de evaluacion y que deberia demostrar el estudiante.
- Cita igualmente el enlace del documento.
- Si más abajo aparece un bloque ENTREGAS DEL CURSO, úsalo para informar de
  los conteos y añade una sugerencia pedagógica breve. Son cifras agregadas:
  no dispones de ningún nombre y no debes inventarlos.
TXT;

    /** @var \PDO|null Conexión de solo lectura, reutilizada en la petición. */
    protected static $pdo = null;

    /**
     * ¿Está el RAG configurado y activo?
     *
     * Si devuelve false, ajax.php cae al FAQ fijo. Esa degradación es
     * deliberada: vale más una respuesta pobre que un chat roto.
     */
    public static function habilitado(): bool {
        $cfg = get_config('local_helizllama');
        return !empty($cfg->rag_enabled)
            && !empty($cfg->ollamaurl)
            && !empty($cfg->pghost)
            && !empty($cfg->pgdbname)
            && !empty($cfg->pguser)
            && !empty($cfg->pgpass);
    }

    /**
     * Conexión de solo lectura a pgvector.
     *
     * @return \PDO
     */
    protected static function conexion(): \PDO {
        if (self::$pdo instanceof \PDO) {
            return self::$pdo;
        }
        $cfg = get_config('local_helizllama');
        $dsn = sprintf(
            'pgsql:host=%s;port=%d;dbname=%s',
            $cfg->pghost,
            (int)($cfg->pgport ?: 5432),
            $cfg->pgdbname
        );
        $pdo = new \PDO($dsn, $cfg->pguser, $cfg->pgpass, [
            \PDO::ATTR_ERRMODE => \PDO::ERRMODE_EXCEPTION,
            \PDO::ATTR_DEFAULT_FETCH_MODE => \PDO::FETCH_ASSOC,
            // Sentencias preparadas de verdad, no interpoladas por el cliente.
            \PDO::ATTR_EMULATE_PREPARES => false,
            \PDO::ATTR_TIMEOUT => 5,
        ]);
        // Que lo imponga el motor y no la buena voluntad de este código.
        $pdo->exec('SET default_transaction_read_only = on');
        self::$pdo = $pdo;
        return $pdo;
    }

    /**
     * Llama a la API de Ollama.
     *
     * Usa la clase curl de Moodle y no curl_exec() a pelo, para que la
     * protección anti-SSRF del sitio siga aplicándose.
     *
     * @param string $ruta  por ejemplo /api/embed
     * @param array  $carga cuerpo JSON
     * @param int    $timeout segundos
     * @return array respuesta decodificada
     * @throws \moodle_exception
     */
    protected static function ollama(string $ruta, array $carga, int $timeout): array {
        global $CFG;

        // La clase curl de Moodle vive aquí y NO se autocarga: sin este
        // require, desde CLI o desde un AJAX temprano da "Class curl not found".
        require_once($CFG->libdir . '/filelib.php');

        $cfg = get_config('local_helizllama');
        $url = rtrim($cfg->ollamaurl, '/') . $ruta;

        $curl = new \curl();
        $curl->setHeader('Content-Type: application/json');
        $respuesta = $curl->post($url, json_encode($carga), [
            'CURLOPT_TIMEOUT' => $timeout,
            'CURLOPT_CONNECTTIMEOUT' => 5,
            'CURLOPT_FOLLOWLOCATION' => 0,
        ]);

        $info = $curl->get_info();
        $codigo = (int)($info['http_code'] ?? 0);

        // Cuando el filtro anti-SSRF de Moodle bloquea la URL, errno queda en 0
        // y solo se puebla ->error. Comprobar únicamente errno hacía que esto
        // se reportara como un inútil "HTTP 0".
        if ($curl->get_errno() || !empty($curl->error)) {
            $detalle = $curl->error ?: ('errno ' . $curl->get_errno());

            // El mensaje de Moodle es "Esta URL está bloqueada" y no dice por
            // qué. Casi siempre es el puerto: curlsecurityallowedport trae solo
            // 80 y 443, y Ollama escucha en el 11434.
            if (stripos($detalle, 'bloquea') !== false
                    || stripos($detalle, 'blocked') !== false) {
                $puerto = parse_url($url, PHP_URL_PORT);
                $detalle .= ' — Moodle bloqueó la salida.';
                if ($puerto && !in_array((string)$puerto, ['80', '443'], true)) {
                    $detalle .= " Añade el puerto {$puerto} a"
                        . ' curlsecurityallowedport en Administración del sitio'
                        . ' → Seguridad → Seguridad HTTP.';
                } else {
                    $detalle .= ' Revisa curlsecurityblockedhosts.';
                }
            }

            throw new \moodle_exception(
                'ragollamaerror', 'local_helizllama', '', $detalle);
        }
        if ($codigo !== 200) {
            throw new \moodle_exception(
                'ragollamaerror', 'local_helizllama', '', "HTTP {$codigo}");
        }

        $datos = json_decode($respuesta, true);
        if (!is_array($datos)) {
            throw new \moodle_exception(
                'ragollamaerror', 'local_helizllama', '', 'respuesta no JSON');
        }
        return $datos;
    }

    /**
     * Vectoriza un texto con el modelo de embeddings.
     *
     * @param string $texto
     * @return float[]
     * @throws \moodle_exception
     */
    public static function embedding(string $texto): array {
        $cfg = get_config('local_helizllama');
        $datos = self::ollama('/api/embed', [
            'model' => $cfg->embedmodel ?: 'bge-m3:latest',
            'input' => $texto,
        ], (int)($cfg->embedtimeout ?: 60));

        $vector = $datos['embeddings'][0] ?? null;
        if (!is_array($vector) || !count($vector)) {
            throw new \moodle_exception(
                'ragollamaerror', 'local_helizllama', '', 'sin embeddings');
        }
        // La columna es vector(1024). Si el admin cambia de modelo y las
        // dimensiones no cuadran, PostgreSQL daría un error opaco más abajo.
        $esperadas = (int)($cfg->embeddim ?: 1024);
        if (count($vector) !== $esperadas) {
            throw new \moodle_exception(
                'ragdimmismatch', 'local_helizllama', '',
                (object)['got' => count($vector), 'expected' => $esperadas]
            );
        }
        return $vector;
    }

    /**
     * Literal de pgvector a partir de un array de floats.
     *
     * @param float[] $vector
     * @return string
     */
    protected static function vector_literal(array $vector): string {
        $partes = [];
        foreach ($vector as $x) {
            $partes[] = number_format((float)$x, 6, '.', '');
        }
        return '[' . implode(',', $partes) . ']';
    }

    /**
     * Módulos que el indexador puede registrar como documento. Es la misma
     * lista del CHECK de rag_knowledge.course_documents.module_type.
     */
    protected const MODULOS_ENLAZABLES = ['assign', 'resource', 'page', 'forum',
        'wiki', 'quiz', 'url', 'folder', 'label', 'book'];

    /**
     * URL de una actividad, construida con el wwwroot de esta instalación.
     *
     * No se usa el source_url guardado en la base: el indexador lo grabó
     * absoluto a partir de su propia configuración, así que apuntaba a la IP
     * de la LAN y no se podía abrir desde fuera. El cmid y el module_type sí
     * son estables, y moodle_url siempre resuelve contra el host por el que
     * el usuario ha entrado de verdad.
     *
     * @param string $tipo    module_type del documento
     * @param int    $cmid    course module id
     * @param int    $courseid para el enlace de respaldo
     * @return string
     */
    protected static function url_actividad(string $tipo, int $cmid, int $courseid): string {
        if ($cmid > 0 && in_array($tipo, self::MODULOS_ENLAZABLES, true)) {
            return (new \moodle_url("/mod/$tipo/view.php", ['id' => $cmid]))->out(false);
        }
        // Sin cmid o con un tipo que no conocemos, el curso es mejor destino
        // que un enlace roto.
        return (new \moodle_url('/course/view.php', ['id' => $courseid]))->out(false);
    }

    /**
     * Fragmentos más cercanos del curso, por distancia coseno.
     *
     * @param int     $courseid
     * @param float[] $vector
     * @param int     $k
     * @param float   $umbral distancia máxima aceptada (0 = idéntico)
     * @return array
     */
    public static function buscar(int $courseid, array $vector, int $k, float $umbral): array {
        $pdo = self::conexion();
        $literal = self::vector_literal($vector);

        // Aísla el curso en la propia base: es la variable que leen las
        // políticas de Row Level Security.
        $set = $pdo->prepare("SELECT set_config('app.current_course_id', :cid, false)");
        $set->execute([':cid' => (string)$courseid]);

        $sql = "SELECT ch.chunk_id,
                       ch.content_chunk,
                       (ch.embedding <=> :vec1::vector) AS distancia,
                       d.document_title,
                       d.module_type,
                       d.section_name,
                       d.source_url,
                       d.moodle_cmid,
                       d.page_count,
                       -- Como entero y no como booleano: PDO/pgsql devuelve
                       -- los bool como 't'/'f' segun la version, y 't' no lo
                       -- reconoce ningun cast de PHP.
                       CASE WHEN d.is_truncated THEN 1 ELSE 0 END AS is_truncated
                  FROM rag_knowledge.document_chunks ch
                  JOIN rag_knowledge.course_documents d
                       ON d.document_id = ch.document_id
                  JOIN rag_knowledge.index_versions v
                       ON v.version_id = d.version_id
                 WHERE ch.moodle_course_id = :cid
                   AND v.index_status = 'active'
                 ORDER BY ch.embedding <=> :vec2::vector
                 LIMIT :k";

        $st = $pdo->prepare($sql);
        $st->bindValue(':vec1', $literal, \PDO::PARAM_STR);
        $st->bindValue(':vec2', $literal, \PDO::PARAM_STR);
        $st->bindValue(':cid', $courseid, \PDO::PARAM_INT);
        $st->bindValue(':k', $k, \PDO::PARAM_INT);
        $st->execute();

        $salida = [];
        foreach ($st->fetchAll() as $fila) {
            $distancia = (float)$fila['distancia'];
            if ($distancia > $umbral) {
                continue;
            }
            $fila['distancia'] = round($distancia, 4);
            $fila['similitud'] = round(1.0 - $distancia, 4);
            // Se descarta la URL grabada y se rehace aquí: ver url_actividad().
            $fila['source_url'] = self::url_actividad(
                (string)($fila['module_type'] ?? ''),
                (int)($fila['moodle_cmid'] ?? 0),
                $courseid
            );
            $salida[] = $fila;
        }
        return $salida;
    }

    /**
     * ¿Hay material indexado y activo para este curso?
     *
     * @param int $courseid
     * @return int número de fragmentos
     */
    public static function fragmentos_indexados(int $courseid): int {
        $pdo = self::conexion();
        $set = $pdo->prepare("SELECT set_config('app.current_course_id', :cid, false)");
        $set->execute([':cid' => (string)$courseid]);
        $st = $pdo->prepare(
            "SELECT COUNT(ch.chunk_id) AS n
               FROM rag_knowledge.document_chunks ch
               JOIN rag_knowledge.course_documents d
                    ON d.document_id = ch.document_id
               JOIN rag_knowledge.index_versions v
                    ON v.version_id = d.version_id
              WHERE ch.moodle_course_id = :cid
                AND v.index_status = 'active'"
        );
        $st->execute([':cid' => $courseid]);
        return (int)($st->fetchColumn() ?: 0);
    }

    /**
     * Fechas oficiales de las actividades del curso, y la fecha de hoy.
     *
     * Sin este bloque el modelo no tiene ninguna noción de tiempo: no sabe
     * qué día es, así que no puede contestar a "¿tengo algo esta semana?", y
     * para las fechas de entrega acaba creyéndose lo que diga la prosa de un
     * documento, que puede estar desactualizada. Las fechas de Moodle son el
     * dato bueno y son las que mandan.
     *
     * No es información sensible (sale en la propia página del curso), así
     * que se le da también al estudiante, al revés que bloque_entregas().
     *
     * Devuelve '' si no hay fechas o si falla: es un extra, no debe tumbar
     * la respuesta.
     *
     * @param int $courseid
     * @return string bloque listo para el prompt, o '' si no hay nada
     */
    protected static function bloque_calendario(int $courseid): string {
        try {
            $pdo = self::conexion();
            $set = $pdo->prepare("SELECT set_config('app.current_course_id', :cid, false)");
            $set->execute([':cid' => (string)$courseid]);

            $st = $pdo->prepare(
                "SELECT a.activity_title,
                        EXTRACT(EPOCH FROM s.due_date)    AS entrega,
                        EXTRACT(EPOCH FROM s.cutoff_date) AS limite
                   FROM rag_chronology.course_activities a
                   JOIN rag_chronology.activity_schedules s
                        ON s.activity_id = a.activity_id
                  WHERE a.moodle_course_id = :cid
                    AND a.is_visible
                    AND s.due_date IS NOT NULL
                  ORDER BY s.due_date"
            );
            $st->execute([':cid' => $courseid]);
            $filas = $st->fetchAll();
        } catch (\Throwable $e) {
            debugging('helizllama: no he podido leer el calendario: '
                      . $e->getMessage(), DEBUG_DEVELOPER);
            return '';
        }

        if (!$filas) {
            return '';
        }

        $ahora = time();
        $lineas = [
            '=== CALENDARIO OFICIAL DEL CURSO ===',
            'Estas fechas vienen de Moodle y son las unicas validas. Si algun',
            'documento del material dice una fecha distinta, manda la de aqui:',
            'usala y avisa de que el documento esta desactualizado. Para',
            'responder a "esta semana", "hoy", "pronto" o parecidos, guiate',
            'solo por este bloque y por la fecha de hoy. No deduzcas fechas',
            'de expresiones como "semana 14" que aparezcan en los documentos.',
            'Hoy es ' . userdate($ahora, '%A, %d de %B de %Y, %H:%M') . '.',
        ];
        foreach ($filas as $f) {
            $entrega = (int)$f['entrega'];
            $dias = (int)floor(($entrega - $ahora) / DAYSECS);
            if ($dias > 1) {
                $estado = sprintf('faltan %d dias', $dias);
            } else if ($dias === 1) {
                $estado = 'manana';
            } else if ($entrega >= $ahora) {
                $estado = 'HOY';
            } else {
                $estado = sprintf('PLAZO VENCIDO hace %d dias', abs($dias));
            }
            $linea = sprintf('- %s | entrega: %s (%s)',
                $f['activity_title'],
                userdate($entrega, '%A %d de %B de %Y, %H:%M'),
                $estado);
            // El cutoff solo interesa mientras siga abierto: es la ultima
            // oportunidad real de entregar algo que ya vencio.
            $limite = (int)($f['limite'] ?? 0);
            if ($limite > $ahora) {
                $linea .= sprintf(' | aun se admite hasta %s',
                    userdate($limite, '%A %d de %B de %Y, %H:%M'));
            }
            $lineas[] = $linea;
        }
        $lineas[] = '=== FIN DEL CALENDARIO ===';
        return implode("\n", $lineas);
    }

    /**
     * Datos de matrícula del curso, leídos de Moodle en el momento.
     *
     * No pasa por el índice ni por Postgres: esto es un hecho estructurado de
     * Moodle, igual que las fechas, y el plugin corre dentro de Moodle. Leerlo
     * en vivo evita que se quede obsoleto entre reindexados.
     *
     * Son cifras agregadas, sin un solo nombre. Aun así se reserva al docente,
     * por coherencia con bloque_entregas() y con la Regla 6.
     *
     * @param int $courseid
     * @return string bloque listo para el prompt, o '' si falla
     */
    protected static function bloque_matricula(int $courseid): string {
        try {
            $contexto = \context_course::instance($courseid);

            $rolesest = array_keys(get_archetype_roles('student'));
            $rolesdoc = array_merge(
                array_keys(get_archetype_roles('editingteacher')),
                array_keys(get_archetype_roles('teacher')));

            $estudiantes = $rolesest ? count_role_users($rolesest, $contexto, true) : 0;
            $docentes    = $rolesdoc ? count_role_users($rolesdoc, $contexto, true) : 0;
        } catch (\Throwable $e) {
            debugging('helizllama: no he podido leer la matricula: '
                      . $e->getMessage(), DEBUG_DEVELOPER);
            return '';
        }

        $lineas = [
            '=== MATRICULA DEL CURSO (dato oficial de Moodle) ===',
            'Cifras agregadas y actuales. Usalas si te preguntan cuanta gente',
            'hay en el curso. No dispones de ningun nombre y no debes inventarlos.',
            sprintf('- Estudiantes matriculados: %d', $estudiantes),
            sprintf('- Docentes asignados: %d', $docentes),
        ];
        if ($estudiantes === 0) {
            $lineas[] = 'Nota: no hay ningun estudiante matriculado todavia.';
        }
        $lineas[] = '=== FIN DE LA MATRICULA ===';
        return implode("\n", $lineas);
    }

    /**
     * Conteos de entrega de las tareas del curso. Regla 6, solo docentes.
     *
     * Son cifras agregadas: la tabla no tiene ninguna columna donde quepa un
     * nombre o un id de alumno, así que no hay nada personal que filtrar.
     *
     * Devuelve '' si no hay datos o si la consulta falla. Que falle no debe
     * tumbar la respuesta: estas cifras son un extra, no el material.
     *
     * @param int $courseid
     * @return string bloque listo para el prompt, o '' si no hay nada
     */
    protected static function bloque_entregas(int $courseid): string {
        try {
            $pdo = self::conexion();
            $set = $pdo->prepare("SELECT set_config('app.current_course_id', :cid, false)");
            $set->execute([':cid' => (string)$courseid]);

            $st = $pdo->prepare(
                "SELECT a.activity_title,
                        s.enrolled_students_count AS matriculados,
                        s.submitted_count         AS entregadas,
                        s.draft_count             AS borradores
                   FROM rag_chronology.course_activities a
                   JOIN rag_chronology.activity_submission_stats s
                        ON s.activity_id = a.activity_id
                  WHERE a.moodle_course_id = :cid
                  ORDER BY a.activity_title"
            );
            $st->execute([':cid' => $courseid]);
            $filas = $st->fetchAll();
        } catch (\Throwable $e) {
            debugging('helizllama: no he podido leer las entregas: '
                      . $e->getMessage(), DEBUG_DEVELOPER);
            return '';
        }

        if (!$filas) {
            return '';
        }

        $lineas = ['=== ENTREGAS DEL CURSO ==='];
        foreach ($filas as $f) {
            $matriculados = (int)$f['matriculados'];
            $entregadas = (int)$f['entregadas'];
            // El porcentaje se calcula aquí y no en el prompt: un modelo de 7B
            // se equivoca dividiendo, y una cifra inventada en un informe al
            // docente es peor que no darla.
            $pct = $matriculados > 0
                ? round(100 * $entregadas / $matriculados, 1)
                : 0.0;
            $lineas[] = sprintf(
                '- %s: %d de %d entregadas (%s%%), %d en borrador',
                $f['activity_title'], $entregadas, $matriculados,
                $pct, (int)$f['borradores']
            );
        }
        $lineas[] = '=== FIN DE ENTREGAS ===';
        return implode("\n", $lineas);
    }

    /** Frases de rechazo reconocidas si el admin no configura otras. */
    const MARCADORES_DEFECTO = "no tengo esa información en el material\n"
        . "no tengo esa informacion en el material\n"
        . "no consta en los materiales de este curso\n"
        . "no consta en el material de este curso";

    /**
     * ¿La respuesta es una declaración de "no sé"?
     *
     * Se compara sin tildes y en minúsculas, porque el modelo no es constante
     * acentuando y una comparación literal fallaría la mitad de las veces.
     *
     * @param string $respuesta
     * @return bool
     */
    protected static function declara_sin_saber(string $respuesta): bool {
        $cfg = get_config('local_helizllama');
        $crudo = trim((string)($cfg->rag_marcadores ?? '')) ?: self::MARCADORES_DEFECTO;

        $normalizar = function (string $s): string {
            // Con barra inicial: dentro de un namespace, una clase sin
            // cualificar se busca en el namespace actual y NO cae al global
            // (las funciones sí, por eso get_config de arriba sí funciona).
            $s = \core_text::strtolower($s);
            return strtr($s, [
                'á' => 'a', 'é' => 'e', 'í' => 'i', 'ó' => 'o', 'ú' => 'u',
                'ü' => 'u', 'ñ' => 'n',
            ]);
        };

        $texto = $normalizar($respuesta);
        foreach (preg_split('/\R/', $crudo) as $marcador) {
            $marcador = trim($marcador);
            if ($marcador === '') {
                continue;
            }
            if (strpos($texto, $normalizar($marcador)) !== false) {
                return true;
            }
        }
        return false;
    }

    /**
     * Responde una pregunta con recuperación aumentada.
     *
     * Nunca lanza excepción: cualquier fallo se devuelve como respuesta de
     * respaldo con el motivo, para que el chat siga usable y el problema quede
     * registrado en los logs.
     *
     * @param string $pregunta
     * @param object $curso    registro del curso
     * @param bool   $isteacher
     * @return array con claves answer, sources, outofcontext, mode, error
     */
    public static function responder(string $pregunta, $curso, bool $isteacher): array {
        $cfg = get_config('local_helizllama');
        $sinmaterial = get_string('rag_nocontext', 'local_helizllama');

        $resultado = [
            'answer' => '',
            'sources' => [],
            // Procedencia fragmento a fragmento, para rag_dialogue.message_chunks.
            // Es distinta de 'sources': esa va al navegador y se deduplica por
            // documento, esta es la evidencia completa y ordenada de qué
            // sustentó la respuesta, que es lo que hay que poder demostrar.
            'citas' => [],
            'outofcontext' => true,
            'mode' => 'rag',
            'model' => (string)($cfg->chatmodel ?: 'mistral:latest'),
            'error' => null,
        ];

        try {
            $vector = self::embedding($pregunta);
            $k = (int)($cfg->rag_k ?: 5);
            $umbral = (float)($cfg->rag_umbral ?: 0.65);
            $fragmentos = self::buscar((int)$curso->id, $vector, $k, $umbral);

            if (!$fragmentos) {
                // Ni se llama al modelo: sin material no hay nada que redactar,
                // y llamarlo solo invitaría a que se lo invente.
                $resultado['answer'] = $sinmaterial;
                $resultado['outofcontext'] = true;
                $resultado['mode'] = 'rag_nocontext';
                $resultado['model'] = 'sin-contexto';
                return $resultado;
            }

            $trozos = [];
            foreach ($fragmentos as $f) {
                // Regla 5: el modelo tiene que saber que lo que lee es un
                // extracto, o presentara como completo el resumen de un
                // documento de 40 paginas.
                $paginas = (int)($f['page_count'] ?? 0);
                $nota = '';
                if ($paginas > 0) {
                    $nota = (int)($f['is_truncated'] ?? 0) === 1
                        ? sprintf(' | RESUMIDO: %d paginas en total, aqui solo las %d primeras',
                                  $paginas, self::PAGINAS_INDEXADAS)
                        : sprintf(' | %d paginas, completo', $paginas);
                }
                $trozos[] = sprintf(
                    "[Documento: %s | %s | %s%s | %s]\n%s",
                    $f['document_title'],
                    $f['module_type'],
                    $f['section_name'] ?? '',
                    $nota,
                    $f['source_url'],
                    $f['content_chunk']
                );
            }

            // Regla 6. $isteacher ya llegaba aqui pero no se usaba para nada:
            // la plantilla no tenia donde meterlo.
            $instrucciones = $isteacher
                ? self::INSTRUCCIONES_DOCENTE
                : self::INSTRUCCIONES_ESTUDIANTE;
            // El calendario se le da a todo el mundo, no solo al docente: sin
            // el, cualquier pregunta con fecha se contesta de oidas. Va dentro
            // de {instrucciones} a proposito, porque ese hueco se anade al
            // final aunque la plantilla de los ajustes no lo tenga.
            $calendario = self::bloque_calendario((int)$curso->id);
            if ($calendario !== '') {
                $instrucciones .= "\n\n" . $calendario;
            }
            if ($isteacher) {
                // La matricula va antes que las entregas: es el dato mas
                // basico y el unico disponible en un curso sin tareas.
                $matricula = self::bloque_matricula((int)$curso->id);
                if ($matricula !== '') {
                    $instrucciones .= "\n\n" . $matricula;
                }
                $entregas = self::bloque_entregas((int)$curso->id);
                if ($entregas !== '') {
                    $instrucciones .= "\n\n" . $entregas;
                }
            }

            $plantilla = trim((string)($cfg->rag_prompt ?? '')) ?: self::PROMPT_DEFECTO;
            $prompt = str_replace(
                ['{curso}', '{contexto}', '{pregunta}', '{instrucciones}'],
                [$curso->fullname, implode("\n\n", $trozos), $pregunta,
                 $instrucciones],
                $plantilla
            );
            // Una plantilla personalizada en los ajustes puede no tener el
            // hueco {instrucciones}. En ese caso las reglas de rol se
            // perderian en silencio, asi que se anaden al final.
            if (strpos($plantilla, '{instrucciones}') === false) {
                $prompt .= "\n\n" . $instrucciones;
            }

            $datos = self::ollama('/api/generate', [
                'model' => $cfg->chatmodel ?: 'mistral:latest',
                'prompt' => $prompt,
                'stream' => false,
                'options' => [
                    'temperature' => (float)($cfg->rag_temperatura ?: 0.2),
                    'num_predict' => (int)($cfg->rag_maxtokens ?: 500),
                    // Se manda explícitamente porque gana a lo que fije el
                    // Modelfile. Con una ventana corta Ollama trunca el prompt
                    // en silencio, y lo primero que se pierde es el principio:
                    // justo donde van las instrucciones y el material.
                    'num_ctx' => (int)($cfg->rag_numctx ?: 8192),
                ],
            ], (int)($cfg->chattimeout ?: 120));

            $respuesta = trim((string)($datos['response'] ?? ''));
            if ($respuesta === '') {
                $resultado['answer'] = $sinmaterial;
                return $resultado;
            }

            // El modelo puede declarar que no sabe aunque se le diera material:
            // eso también cuenta como fuera de contexto para las métricas.
            //
            // Las frases son configurables porque un modelo con SYSTEM propio
            // (por ejemplo uno creado con un Modelfile) usa su propia redacción.
            // Si la lista no la incluye, esas respuestas se registran como
            // contestadas y la métrica de preguntas sin responder —la más
            // valiosa del sistema— queda falseada en silencio.
            $declarasinsaber = self::declara_sin_saber($respuesta);

            $resultado['answer'] = $respuesta;
            $resultado['outofcontext'] = $declarasinsaber;

            // Las fuentes se muestran al estudiante: una respuesta sin
            // procedencia no es verificable.
            if (!$declarasinsaber) {
                $vistos = [];
                $rango = 0;
                foreach ($fragmentos as $f) {
                    // La cita se guarda por fragmento, sin deduplicar: dos
                    // fragmentos del mismo documento son dos evidencias.
                    // rank_position arranca en 1 porque la tabla lo exige
                    // con un CHECK (rank_position > 0).
                    $resultado['citas'][] = [
                        'chunk_id' => (int)$f['chunk_id'],
                        'rank' => ++$rango,
                        'similarity' => $f['similitud'],
                        'cmid' => (int)$f['moodle_cmid'],
                        'type' => $f['module_type'],
                        'title' => $f['document_title'],
                        'url' => $f['source_url'],
                    ];

                    $clave = $f['source_url'];
                    if (isset($vistos[$clave])) {
                        continue;
                    }
                    $vistos[$clave] = true;
                    $resultado['sources'][] = [
                        'title' => $f['document_title'],
                        'url' => $f['source_url'],
                        'type' => $f['module_type'],
                        'similarity' => $f['similitud'],
                    ];
                }
            }
            return $resultado;

        } catch (\Throwable $e) {
            // Degradar al FAQ fijo, no romper el chat.
            debugging('HelizLlama RAG: ' . $e->getMessage(), DEBUG_DEVELOPER);
            $resultado['mode'] = 'faq';
            // El modelo no intervino: registrarlo con su nombre falsearía la
            // telemetría y haría pasar por respuestas del modelo las que en
            // realidad dio el FAQ fijo.
            $resultado['model'] = 'faq-respaldo';
            $resultado['citas'] = [];
            $resultado['error'] = $e->getMessage();
            $resultado['answer'] = faq_service::answer($pregunta, $isteacher);
            $resultado['outofcontext'] =
                ($resultado['answer'] === get_string('fallback_answer', 'local_helizllama'));
            return $resultado;
        }
    }
}
