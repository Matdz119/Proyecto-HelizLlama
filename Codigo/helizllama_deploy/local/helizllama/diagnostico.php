<?php
/**
 * Diagnóstico de la conexión con PostgreSQL. Solo para administradores.
 *
 * pg_store nunca lanza errores hacia arriba para no dejar al usuario sin
 * asistente si la base falla. Eso es correcto en producción, pero deja ciego al
 * administrador: esta página es la contrapartida, muestra el error real.
 */

require(__DIR__ . '/../../config.php');

require_login();
require_capability('moodle/site:config', context_system::instance());

$PAGE->set_url('/local/helizllama/diagnostico.php');
$PAGE->set_context(context_system::instance());
$PAGE->set_title('Diagnóstico HelizLlama');
$PAGE->set_heading('Diagnóstico HelizLlama');

echo $OUTPUT->header();

$cfg = get_config('local_helizllama');

echo html_writer::tag('h3', '1. Configuración del plugin');

$filas = [
    'Guardar conversaciones' => !empty($cfg->persist_enabled) ? 'ACTIVADO' : 'DESACTIVADO',
    'Servidor'   => $cfg->pghost ?? '(vacío)',
    'Puerto'     => $cfg->pgport ?? '(vacío)',
    'Base'       => $cfg->pgdbname ?? '(vacío)',
    'Usuario'    => $cfg->pguser ?? '(vacío)',
    'Contraseña' => !empty($cfg->pgpass) ? 'definida (' . strlen($cfg->pgpass) . ' caracteres)' : 'VACÍA',
    'Sal HMAC'   => !empty($cfg->hmac_salt) ? 'definida (' . strlen($cfg->hmac_salt) . ' caracteres)' : 'VACÍA',
    'Clave AES'  => !empty($cfg->crypto_key) ? 'definida (' . strlen($cfg->crypto_key) . ' caracteres)' : 'VACÍA',
];

$tabla = new html_table();
$tabla->head = ['Ajuste', 'Valor'];
foreach ($filas as $k => $v) {
    $tabla->data[] = [$k, $v];
}
echo html_writer::table($tabla);

echo html_writer::tag('h3', 'Modo de respuesta');
if (\local_helizllama\local\orquestador::habilitado()) {
    $salud = \local_helizllama\local\orquestador::salud();
    echo $OUTPUT->notification(
        'Orquestador: HTTP ' . $salud['http']
        . ' | base vectorial: ' . ($salud['database'] ? 'disponible' : 'NO disponible')
        . ' | modelo: ' . ($salud['ollama'] ? 'disponible' : 'NO disponible'),
        ($salud['database'] && $salud['ollama']) ? 'success' : 'warning');
} else {
    echo html_writer::tag('p', 'Directo: el plugin consulta la base y el modelo por su cuenta.');
}

echo html_writer::tag('h3', '2. Extensión PHP');
echo html_writer::tag('p', extension_loaded('pdo_pgsql')
    ? 'pdo_pgsql está cargada.'
    : 'pdo_pgsql NO está cargada. Falta instalar php8.3-pgsql o reiniciar Apache.');

echo html_writer::tag('h3', '3. Prueba de escritura real');

if (!\local_helizllama\local\pg_store::habilitado()) {
    echo $OUTPUT->notification(
        'La persistencia está desactivada o falta algún ajuste obligatorio. '
        . 'Revisa la tabla de arriba.',
        'warning'
    );
} else {
    try {
        $dsn = sprintf('pgsql:host=%s;port=%d;dbname=%s',
            $cfg->pghost, (int)$cfg->pgport, $cfg->pgdbname);
        $pdo = new PDO($dsn, $cfg->pguser, $cfg->pgpass, [
            PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION,
            PDO::ATTR_EMULATE_PREPARES => false,
        ]);

        echo $OUTPUT->notification('Conexión establecida correctamente.', 'success');

        $pdo->beginTransaction();

        // RLS exige indicar el curso; con true solo vale en esta transacción.
        $pdo->exec("SELECT set_config('app.current_course_id', '0', true)");

        $st = $pdo->prepare(
            'INSERT INTO rag_dialogue.conversations (user_hash, moodle_course_id, user_role)
             VALUES (rag_security.anonymize_identifier(:raw, :salt), :c, :r)
             RETURNING conversation_id'
        );
        $st->execute([':raw' => 'diagnostico', ':salt' => $cfg->hmac_salt,
                      ':c' => 0, ':r' => 'student']);
        $convid = $st->fetchColumn();

        $st2 = $pdo->prepare(
            'INSERT INTO rag_dialogue.messages (conversation_id, sender_type, message_content)
             VALUES (:c, :s, rag_security.encrypt_text(:t, :k))
             RETURNING message_id'
        );
        $st2->execute([':c' => $convid, ':s' => 'user',
                       ':t' => 'prueba de diagnostico', ':k' => $cfg->crypto_key]);

        // Se deshace: esta prueba no debe ensuciar los datos de la demostración.
        $pdo->rollBack();

        echo $OUTPUT->notification(
            'Escritura y cifrado correctos. La prueba se deshizo con ROLLBACK, '
            . 'así que no queda nada guardado.',
            'success'
        );

    } catch (Throwable $e) {
        echo $OUTPUT->notification('FALLO: ' . s($e->getMessage()), 'error');
    }
}

echo $OUTPUT->footer();
