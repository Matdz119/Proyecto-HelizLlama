<?php
/**
 * Botón «Actualizar material»: inicia una indexación o consulta su estado.
 */

define('AJAX_SCRIPT', true);
define('NO_DEBUG_DISPLAY', true);

require(__DIR__ . '/../../config.php');

if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
    throw new \moodle_exception('invalidrequest', 'error');
}

$courseid = required_param('courseid', PARAM_INT);
$jobid = optional_param('jobid', 0, PARAM_INT);

$course = get_course($courseid);
require_login($course, false);
require_sesskey();
$context = context_course::instance($course->id);
require_capability('local/helizllama:index', $context);

header('Content-Type: application/json; charset=utf-8');
header('X-Content-Type-Options: nosniff');

$rol = \local_helizllama\local\pg_store::rol_desde_contexto($context);
\core\session\manager::write_close();

$r = null;
if (\local_helizllama\local\indexacion::curso_activo((int)$course->id)) {
    $r = $jobid
        ? \local_helizllama\local\orquestador::estado_indexacion((int)$USER->id, (int)$course->id, $rol, $jobid)
        : \local_helizllama\local\orquestador::indexar((int)$USER->id, (int)$course->id, $rol, false);
}
if ($r === null) {
    http_response_code(503);
    echo json_encode(['error' => get_string('index_error', 'block_helizllama')]);
    exit;
}
echo json_encode(['jobid' => (int)$r['job_id'], 'status' => (string)$r['status']]);
