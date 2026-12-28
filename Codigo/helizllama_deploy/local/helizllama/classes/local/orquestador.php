<?php
namespace local_helizllama\local;

defined('MOODLE_INTERNAL') || die();

/**
 * Cliente del orquestador FastAPI.
 *
 * El plugin comprueba quién es el usuario y qué puede hacer; el orquestador
 * busca, aplica los controles y llama al modelo. La identidad viaja en un token
 * firmado de corta duración, así que el navegador nunca ve la clave ni puede
 * cambiar el curso o el rol.
 */
class orquestador {

    /** Vida del token en segundos. El orquestador rechaza más de 300. */
    const VIDA_TOKEN = 120;

    /** Usuario de las tareas automáticas. */
    const SISTEMA = 0;

    /** ¿Está elegido este modo y completa su configuración? */
    public static function habilitado(): bool {
        $cfg = get_config('local_helizllama');
        return ($cfg->modo ?? 'directo') === 'orquestador'
            && !empty($cfg->orq_url)
            && strlen((string)($cfg->orq_clave ?? '')) >= 32;
    }

    protected static function token(int $userid, int $courseid, string $rol, string $alcance): string {
        $ahora = time();
        return \Firebase\JWT\JWT::encode([
            'iss' => 'moodle',
            'aud' => 'helizllama-orquestador',
            'sub' => (string)$userid,
            'course_id' => $courseid,
            'role' => $rol,
            'scope' => $alcance,
            'iat' => $ahora,
            'exp' => $ahora + self::VIDA_TOKEN,
        ], get_config('local_helizllama', 'orq_clave'), 'HS256');
    }

    /**
     * Hace una petición y devuelve [código HTTP, datos]. Código 0 = sin conexión.
     */
    protected static function peticion(string $ruta, ?array $carga, ?string $token, int $timeout): array {
        global $CFG;
        require_once($CFG->libdir . '/filelib.php');

        // El filtro de Moodle bloquea direcciones privadas y puertos distintos
        // de 80 y 443. Aquí se omite solo para esta URL, que la fija el
        // administrador y nunca viene del usuario. No se siguen redirecciones.
        $curl = new \curl(['ignoresecurity' => true]);
        $curl->setHeader('Content-Type: application/json');
        if ($token !== null) {
            $curl->setHeader('Authorization: Bearer ' . $token);
        }
        $url = rtrim((string)get_config('local_helizllama', 'orq_url'), '/') . $ruta;
        $opciones = [
            'CURLOPT_TIMEOUT' => $timeout,
            'CURLOPT_CONNECTTIMEOUT' => 5,
            'CURLOPT_FOLLOWLOCATION' => 0,
            'CURLOPT_PROTOCOLS' => CURLPROTO_HTTP | CURLPROTO_HTTPS,
        ];
        $cuerpo = $carga === null
            ? $curl->get($url, [], $opciones)
            : $curl->post($url, json_encode($carga), $opciones);

        if ($curl->get_errno()) {
            return [0, []];
        }
        $datos = json_decode((string)$cuerpo, true);
        return [(int)($curl->get_info()['http_code'] ?? 0), is_array($datos) ? $datos : []];
    }

    /**
     * Pregunta al orquestador.
     *
     * Nunca lanza excepción. Si falla, 'mode' vale 'faq' y la respuesta sale del
     * FAQ fijo, igual que en el modo directo.
     *
     * @return array answer, sources, citas, outofcontext, mode, model, messageid, limitado
     */
    public static function responder(int $userid, int $courseid, string $rol,
                                     string $pregunta, bool $isteacher): array {
        try {
            [$codigo, $d] = self::peticion('/v1/chat',
                ['course_id' => $courseid, 'question' => $pregunta],
                self::token($userid, $courseid, $rol, 'chat'),
                (int)(get_config('local_helizllama', 'orq_timeout') ?: 150));
        } catch (\Throwable $e) {
            debugging('HelizLlama orquestador: ' . $e->getMessage(), DEBUG_DEVELOPER);
            [$codigo, $d] = [0, []];
        }

        if ($codigo === 200 && isset($d['answer'])) {
            return [
                'answer' => (string)$d['answer'],
                'sources' => (array)($d['sources'] ?? []),
                'citas' => [],
                'outofcontext' => !empty($d['out_of_context']),
                'mode' => 'orquestador',
                'model' => (string)($d['model'] ?? ''),
                // Ya lo guardó el orquestador: no hay que guardarlo otra vez.
                'messageid' => isset($d['message_id']) ? (int)$d['message_id'] : null,
                'limitado' => false,
            ];
        }

        if ($codigo !== 429) {
            // Sin el detalle de la pregunta: solo el código, para el administrador.
            error_log("local_helizllama: el orquestador devolvió HTTP {$codigo}");
        }
        $respuesta = faq_service::answer($pregunta, $isteacher);
        $sinrespuesta = $respuesta === get_string('fallback_answer', 'local_helizllama');
        return [
            'answer' => $sinrespuesta
                ? get_string('orq_nodisponible', 'local_helizllama') : $respuesta,
            'sources' => [],
            'citas' => [],
            'outofcontext' => $sinrespuesta,
            'mode' => 'faq',
            'model' => 'faq-respaldo',
            'messageid' => null,
            'limitado' => $codigo === 429,
        ];
    }

    /** @return bool|null null si no se pudo contactar con el orquestador. */
    public static function valorar(int $userid, int $courseid, string $rol,
                                   int $messageid, bool $util, string $comentario): ?bool {
        try {
            [$codigo, $d] = self::peticion('/v1/feedback', [
                'course_id' => $courseid, 'message_id' => $messageid,
                'useful' => $util, 'comment' => $comentario,
            ], self::token($userid, $courseid, $rol, 'feedback'), 15);
        } catch (\Throwable $e) {
            return null;
        }
        return $codigo === 200 ? !empty($d['saved']) : null;
    }

    /**
     * Pide indexar un curso. Con $solocambios no se crea una versión nueva si
     * el material sigue igual.
     *
     * @return array|null job_id y status, o null si el orquestador no aceptó.
     */
    public static function indexar(int $userid, int $courseid, string $rol, bool $solocambios): ?array {
        return self::trabajo('/v1/index', ['course_id' => $courseid, 'only_if_changed' => $solocambios],
            self::token($userid, $courseid, $rol, 'index'), 202);
    }

    /** @return array|null job_id y status. */
    public static function estado_indexacion(int $userid, int $courseid, string $rol, int $jobid): ?array {
        return self::trabajo('/v1/index/' . $jobid, null,
            self::token($userid, $courseid, $rol, 'index'), 200);
    }

    protected static function trabajo(string $ruta, ?array $carga, string $token, int $esperado): ?array {
        [$codigo, $d] = self::peticion($ruta, $carga, $token, 30);
        if ($codigo === $esperado && isset($d['job_id'], $d['status'])) {
            return $d;
        }
        error_log("local_helizllama: indexación, el orquestador devolvió HTTP {$codigo}");
        return null;
    }

    /** Estado del servicio, para la página de diagnóstico. */
    public static function salud(): array {
        [$codigo, $d] = self::peticion('/health', null, null, 12);
        return ['http' => $codigo, 'database' => !empty($d['database']), 'ollama' => !empty($d['ollama'])];
    }
}
