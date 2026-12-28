<?php
/**
 * Endpoint AJAX para valorar una respuesta del asistente.
 *
 * Llena rag_dialogue.message_feedback, que es la tabla que alimenta las
 * columnas useful_ratings / not_useful_ratings de la vista v_course_usage.
 * Sin esto, esa métrica -la que dice si el asistente sirve de algo- siempre
 * vale cero.
 */

define('AJAX_SCRIPT', true);
define('NO_DEBUG_DISPLAY', true); // Que un error de PHP no escupa rutas ni SQL al navegador.

require(__DIR__ . '/../../config.php');

/** Longitud máxima del comentario libre. */
const HELIZLLAMA_MAX_COMENTARIO = 500;

if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
    throw new \moodle_exception('invalidrequest', 'error');
}

$courseid = required_param('courseid', PARAM_INT);
$messageid = required_param('messageid', PARAM_INT);
$useful = required_param('useful', PARAM_BOOL);
$comentario = optional_param('comment', '', PARAM_TEXT);

$course = get_course($courseid);

// Las mismas comprobaciones que ajax.php: la matrícula se valida aquí también
// y no se da por hecha porque el usuario ya preguntara antes.
require_login($course, false);
require_sesskey();

$context = context_course::instance($course->id);
require_capability('local/helizllama:use', $context);

if (isguestuser()) {
    throw new \moodle_exception('noguest');
}

header('Content-Type: application/json; charset=utf-8');
header('X-Content-Type-Options: nosniff');

$comentario = trim($comentario);
if (core_text::strlen($comentario) > HELIZLLAMA_MAX_COMENTARIO) {
    $comentario = core_text::substr($comentario, 0, HELIZLLAMA_MAX_COMENTARIO);
}

$ok = null;
if (\local_helizllama\local\orquestador::habilitado()) {
    $ok = \local_helizllama\local\orquestador::valorar(
        (int)$USER->id, (int)$course->id,
        \local_helizllama\local\pg_store::rol_desde_contexto($context),
        $messageid, (bool)$useful, $comentario);
}
if ($ok === null) {
    // Modo directo, o el orquestador no respondió.
    $ok = \local_helizllama\local\pg_store::valorar(
        $USER->id,
        $course->id,
        $messageid,
        (bool)$useful,
        $comentario
    );
}

// Un false aquí significa que el mensaje no es de este usuario o que la
// persistencia está apagada. En ninguno de los dos casos se detalla el motivo:
// distinguirlos permitiría sondear qué message_id existen.
echo json_encode(['saved' => $ok]);
