<?php
/**
 * Endpoint AJAX del popup del asistente HelizLlama.
 *
 * Resuelve con el núcleo RAG (rag_service) cuando está habilitado: vectoriza
 * la pregunta, recupera los fragmentos del curso desde pgvector y deja que el
 * modelo redacte solo con ese material. Si algo falla por el camino degrada al
 * FAQ fijo por rol, para que el chat siga usable.
 *
 * El intercambio se persiste en PostgreSQL con su procedencia fragmento a
 * fragmento, que es lo que permite demostrar de dónde salió cada respuesta.
 */

define('AJAX_SCRIPT', true);
define('NO_DEBUG_DISPLAY', true); // Que un error de PHP no escupa rutas ni SQL al navegador.

require(__DIR__ . '/../../config.php');

/** Longitud máxima de una pregunta. */
const HELIZLLAMA_MAX_PREGUNTA = 1000;

// Solo POST: evita que una pregunta quede registrada en logs de acceso o en el
// historial del navegador, y descarta peticiones disparadas desde un <img src>.
if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
    throw new \moodle_exception('invalidrequest', 'error');
}

$courseid = required_param('courseid', PARAM_INT);
$question = required_param('question', PARAM_TEXT);

$course = get_course($courseid);

// require_login con el curso valida además la matrícula: tener la capacidad en
// un contexto superior no basta para consultar sobre un curso ajeno.
require_login($course, false);
require_sesskey();

$context = context_course::instance($course->id);
require_capability('local/helizllama:use', $context);

// Un invitado no tiene identidad estable ni matrícula real.
if (isguestuser()) {
    throw new \moodle_exception('noguest');
}

header('Content-Type: application/json; charset=utf-8');
header('X-Content-Type-Options: nosniff');

if (!\local_helizllama\local\rate_limiter::permitir($USER->id)) {
    http_response_code(429);
    echo json_encode(['error' => get_string('ratelimited', 'local_helizllama')]);
    exit;
}

$question = trim($question);

if ($question === '') {
    echo json_encode(['answer' => '']);
    exit;
}

if (core_text::strlen($question) > HELIZLLAMA_MAX_PREGUNTA) {
    http_response_code(400);
    echo json_encode(['error' => get_string('questiontoolong', 'local_helizllama')]);
    exit;
}

\local_helizllama\event\question_asked::create([
    'context' => $context,
    'courseid' => $course->id,
])->trigger();

$isteacher = has_capability('local/helizllama:viewteacherfaq', $context);

// Vectorizar y generar pueden tardar bastante si Ollama tiene el modelo frío
// (medido: ~17 s el embedding, ~6 s la generación). Sin esto PHP cortaría la
// petición antes de que el modelo termine de cargar.
\core_php_time_limit::raise(180);

$inicio = microtime(true);
$fuentes = [];
$citas = [];
$rol = \local_helizllama\local\pg_store::rol_desde_contexto($context);
$guardado = false;

if (\local_helizllama\local\orquestador::habilitado()) {
    // Libera la sesión: si no, el usuario no podría abrir otra página de Moodle
    // mientras el modelo redacta.
    \core\session\manager::write_close();

    $r = \local_helizllama\local\orquestador::responder(
        (int)$USER->id, (int)$course->id, $rol, $question, $isteacher);
    if ($r['limitado']) {
        http_response_code(429);
        echo json_encode(['error' => get_string('ratelimited', 'local_helizllama')]);
        exit;
    }
    $answer = $r['answer'];
    $fuentes = $r['sources'];
    $sincontexto = $r['outofcontext'];
    $modelo = $r['model'];
    $degradado = ($r['mode'] === 'faq');
    $guardado = !$degradado;
    $messageid = $r['messageid'];
} else if (\local_helizllama\local\rag_service::habilitado()) {
    $r = \local_helizllama\local\rag_service::responder($question, $course, $isteacher);
    $answer = $r['answer'];
    $fuentes = $r['sources'];
    $citas = $r['citas'];
    $sincontexto = $r['outofcontext'];
    $modelo = $r['model'];
    // 'rag' es el único camino en que el modelo redactó de verdad; 'faq'
    // significa que el RAG falló y contestó el respaldo fijo.
    $degradado = ($r['mode'] === 'faq');
} else {
    // Sin RAG configurado, el FAQ fijo por rol. "Sin contexto" equivale a haber
    // caído en el mensaje de respaldo: es la misma señal que da el RAG.
    $answer = \local_helizllama\local\faq_service::answer($question, $isteacher);
    $sincontexto = ($answer === get_string('fallback_answer', 'local_helizllama'));
    $modelo = 'faq-sin-rag';
    $degradado = true;
}

$latencia = (int)round((microtime(true) - $inicio) * 1000);

// El orquestador guarda sus propias respuestas; el respaldo se guarda aquí.
if (!$guardado) {
    $messageid = \local_helizllama\local\pg_store::guardar_intercambio(
        $USER->id,
        $course->id,
        $rol,
        $question,
        $answer,
        $latencia,
        $sincontexto,
        $citas,
        $modelo,
        $degradado
    );
}

// Las fuentes van al cliente para que el estudiante pueda verificar la
// respuesta. Solo título, URL y tipo: nada del contenido recuperado, que ya
// está en la respuesta.
// El id del mensaje viaja al cliente para que pueda valorar la respuesta. No
// es un dato sensible y no basta para leer nada: feedback.php comprueba que el
// mensaje pertenezca a una conversación de quien lo envía antes de aceptarlo.
echo json_encode([
    'answer' => $answer,
    'sources' => $fuentes,
    'messageid' => $messageid,
]);
