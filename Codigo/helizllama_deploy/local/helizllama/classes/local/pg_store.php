<?php
namespace local_helizllama\local;

defined('MOODLE_INTERNAL') || die();

/**
 * Persistencia del diálogo en PostgreSQL (esquema rag_dialogue).
 *
 * El cifrado se hace en la base, no en PHP, y es deliberado: así la clave viaja
 * como parámetro de una consulta preparada y el dato nunca existe en claro
 * dentro de las tablas, ni siquiera un instante. Un superusuario de PostgreSQL
 * que haga SELECT ve bytes, no texto.
 *
 * Dos mecanismos distintos, a propósito:
 *   - user_hash        -> HMAC-SHA256. Una sola vía: jamás se recupera el id.
 *   - message_content  -> AES-256 (pgcrypto). Doble vía: se descifra con clave.
 */
class pg_store {

    /** @var \PDO|null */
    protected static $pdo = null;

    /**
     * ¿Está configurada y activa la persistencia?
     */
    public static function habilitado(): bool {
        $cfg = get_config('local_helizllama');
        return !empty($cfg->persist_enabled)
            && !empty($cfg->pgpass)
            && !empty($cfg->hmac_salt)
            && !empty($cfg->crypto_key);
    }

    protected static function conexion(): \PDO {
        if (self::$pdo instanceof \PDO) {
            return self::$pdo;
        }

        $cfg = get_config('local_helizllama');
        $dsn = sprintf(
            'pgsql:host=%s;port=%d;dbname=%s',
            $cfg->pghost ?: 'localhost',
            (int)($cfg->pgport ?: 5432),
            $cfg->pgdbname ?: 'helizllama'
        );

        self::$pdo = new \PDO($dsn, $cfg->pguser, $cfg->pgpass, [
            \PDO::ATTR_ERRMODE => \PDO::ERRMODE_EXCEPTION,
            // Consultas preparadas de verdad del lado del servidor: el texto de
            // la pregunta nunca se concatena dentro del SQL.
            \PDO::ATTR_EMULATE_PREPARES => false,
        ]);

        return self::$pdo;
    }

    /**
     * Devuelve el hilo abierto del usuario en el curso, o crea uno nuevo.
     *
     * @return int conversation_id
     */
    protected static function conversacion(\PDO $pdo, int $userid, int $courseid, string $role): int {
        $cfg = get_config('local_helizllama');

        $hash = $pdo->prepare(
            'SELECT rag_security.anonymize_identifier(:raw, :salt)'
        );
        $hash->execute([':raw' => (string)$userid, ':salt' => $cfg->hmac_salt]);
        $userhash = $hash->fetchColumn();

        // Se reutiliza el hilo si hubo actividad en la última hora, para no
        // crear una conversación por cada pregunta suelta.
        $buscar = $pdo->prepare(
            'SELECT conversation_id
               FROM rag_dialogue.conversations
              WHERE user_hash = :h
                AND moodle_course_id = :c
                AND last_activity_at > now() - interval \'1 hour\'
              ORDER BY last_activity_at DESC
              LIMIT 1'
        );
        $buscar->execute([':h' => $userhash, ':c' => $courseid]);
        $existente = $buscar->fetchColumn();

        if ($existente) {
            $tocar = $pdo->prepare(
                'UPDATE rag_dialogue.conversations
                    SET last_activity_at = now()
                  WHERE conversation_id = :id'
            );
            $tocar->execute([':id' => $existente]);
            return (int)$existente;
        }

        $crear = $pdo->prepare(
            'INSERT INTO rag_dialogue.conversations
                 (user_hash, moodle_course_id, user_role)
             VALUES (:h, :c, :r)
             RETURNING conversation_id'
        );
        $crear->execute([':h' => $userhash, ':c' => $courseid, ':r' => $role]);

        return (int)$crear->fetchColumn();
    }

    protected static function mensaje(\PDO $pdo, int $conversationid, string $sender, string $texto): int {
        $cfg = get_config('local_helizllama');

        $sql = $pdo->prepare(
            'INSERT INTO rag_dialogue.messages
                 (conversation_id, sender_type, message_content)
             VALUES (:c, :s, rag_security.encrypt_text(:texto, :clave))
             RETURNING message_id'
        );
        $sql->execute([
            ':c' => $conversationid,
            ':s' => $sender,
            ':texto' => $texto,
            ':clave' => $cfg->crypto_key,
        ]);

        return (int)$sql->fetchColumn();
    }

    /**
     * Guarda las citas que sustentaron la respuesta.
     *
     * Se copian el título, la URL, el tipo y el cmid dentro de la propia fila
     * en lugar de confiar en el JOIN hacia document_chunks. Es deliberado: el
     * indexador purga las versiones antiguas del índice, y con ellas
     * desaparecen los fragmentos. Si la cita dependiera de que el fragmento
     * siga existiendo, la procedencia de las respuestas antiguas se borraría
     * sola al tercer reindexado. Con la copia, chunk_id queda en NULL y la
     * cita sigue siendo legible y enlazable.
     *
     * @param \PDO  $pdo
     * @param int   $messageid
     * @param int   $courseid
     * @param array $citas lista con chunk_id, rank, similarity, cmid, type, title, url
     */
    protected static function citas(\PDO $pdo, int $messageid, int $courseid, array $citas): void {
        if (!$citas) {
            return;
        }

        $sql = $pdo->prepare(
            'INSERT INTO rag_dialogue.message_chunks
                 (message_id, chunk_id, similarity_score, rank_position,
                  moodle_course_id, moodle_cmid, module_type,
                  document_title, source_url)
             VALUES (:msg, :chunk, :sim, :rank, :curso, :cmid, :tipo,
                     :titulo, :url)
             ON CONFLICT (message_id, rank_position) DO NOTHING'
        );

        foreach ($citas as $c) {
            $sql->execute([
                ':msg' => $messageid,
                ':chunk' => (int)($c['chunk_id'] ?? 0) ?: null,
                ':sim' => (float)($c['similarity'] ?? 0),
                ':rank' => (int)($c['rank'] ?? 1),
                ':curso' => $courseid,
                ':cmid' => (int)($c['cmid'] ?? 0),
                ':tipo' => \core_text::substr((string)($c['type'] ?? ''), 0, 16),
                ':titulo' => \core_text::substr((string)($c['title'] ?? ''), 0, 255),
                ':url' => \core_text::substr((string)($c['url'] ?? ''), 0, 512),
            ]);
        }
    }

    /**
     * Guarda la pregunta del usuario y la respuesta del asistente.
     *
     * Nunca lanza excepción hacia arriba: si PostgreSQL está apagado, el chat
     * debe seguir respondiendo. Perder una métrica es aceptable; dejar al
     * usuario sin asistente, no.
     *
     * @param array  $citas     procedencia por fragmento, de rag_service::responder()
     * @param string $modelo    modelo que redactó de verdad la respuesta
     * @param bool   $degradado true si se respondió con el FAQ fijo
     * @return int|null message_id de la respuesta, o null si no se guardó.
     */
    public static function guardar_intercambio(
        int $userid,
        int $courseid,
        string $role,
        string $pregunta,
        string $respuesta,
        int $latenciams,
        bool $sincontexto,
        array $citas = [],
        string $modelo = 'desconocido',
        bool $degradado = false
    ): ?int {
        if (!self::habilitado()) {
            return null;
        }

        try {
            $pdo = self::conexion();
            $pdo->beginTransaction();

            // Aísla el curso en la propia base: es la variable que leen las
            // políticas de Row Level Security de conversations y message_chunks.
            // Sin esto las políticas se cumplen por la vía permisiva (la
            // variable sin fijar deja pasar todo), así que el aislamiento
            // quedaría apoyado solo en los WHERE de este fichero.
            $rls = $pdo->prepare("SELECT set_config('app.current_course_id', :cid, false)");
            $rls->execute([':cid' => (string)$courseid]);

            $conversationid = self::conversacion($pdo, $userid, $courseid, $role);
            self::mensaje($pdo, $conversationid, 'user', $pregunta);
            $messageid = self::mensaje($pdo, $conversationid, 'assistant', $respuesta);

            $telemetria = $pdo->prepare(
                'INSERT INTO rag_dialogue.assistant_telemetry
                     (message_id, model_name, latency_ms, is_out_of_context, is_degraded)
                 VALUES (:m, :modelo, :lat, :ooc, :deg)'
            );
            $telemetria->execute([
                ':m' => $messageid,
                ':modelo' => \core_text::substr($modelo, 0, 50),
                ':lat' => $latenciams,
                ':ooc' => $sincontexto ? 'true' : 'false',
                ':deg' => $degradado ? 'true' : 'false',
            ]);

            self::citas($pdo, $messageid, $courseid, $citas);

            $pdo->commit();
            return $messageid;

        } catch (\Throwable $e) {
            if (isset($pdo) && $pdo->inTransaction()) {
                $pdo->rollBack();
            }
            // El detalle va al log del servidor, nunca al navegador: un mensaje
            // de error de BD puede revelar nombres de tablas y usuarios.
            debugging('local_helizllama: fallo al persistir el diálogo: '
                . $e->getMessage(), DEBUG_DEVELOPER);
            return null;
        }
    }

    /**
     * Registra si una respuesta le sirvió al usuario.
     *
     * La autorización se hace contra el hash, no contra el id: se recalcula el
     * HMAC del usuario que envía y se exige que el mensaje cuelgue de una
     * conversación con ese mismo hash. Así un message_id ajeno no se puede
     * valorar aunque se adivine, y de paso no hace falta guardar en ninguna
     * parte la relación entre el id real y el hash.
     *
     * @return bool true si se guardó
     */
    public static function valorar(
        int $userid,
        int $courseid,
        int $messageid,
        bool $util,
        string $comentario = ''
    ): bool {
        if (!self::habilitado()) {
            return false;
        }

        try {
            $cfg = get_config('local_helizllama');
            $pdo = self::conexion();

            $rls = $pdo->prepare("SELECT set_config('app.current_course_id', :cid, false)");
            $rls->execute([':cid' => (string)$courseid]);

            $hash = $pdo->prepare('SELECT rag_security.anonymize_identifier(:raw, :salt)');
            $hash->execute([':raw' => (string)$userid, ':salt' => $cfg->hmac_salt]);
            $userhash = $hash->fetchColumn();

            // Que el mensaje sea del asistente y no del propio usuario: no
            // tiene sentido valorar tu propia pregunta.
            $duenyo = $pdo->prepare(
                'SELECT 1
                   FROM rag_dialogue.messages m
                   JOIN rag_dialogue.conversations c
                        ON c.conversation_id = m.conversation_id
                  WHERE m.message_id = :m
                    AND m.sender_type = \'assistant\'
                    AND c.user_hash = :h
                    AND c.moodle_course_id = :cid'
            );
            $duenyo->execute([':m' => $messageid, ':h' => $userhash, ':cid' => $courseid]);
            if (!$duenyo->fetchColumn()) {
                return false;
            }

            // UNIQUE (message_id): cambiar de opinión sobrescribe el voto en
            // lugar de duplicarlo, que es lo que haría un INSERT a secas.
            $guardar = $pdo->prepare(
                'INSERT INTO rag_dialogue.message_feedback
                     (message_id, is_useful, feedback_comment)
                 VALUES (:m, :u, :c)
                 ON CONFLICT (message_id) DO UPDATE SET
                     is_useful        = EXCLUDED.is_useful,
                     feedback_comment = EXCLUDED.feedback_comment,
                     created_at       = now()'
            );
            $guardar->execute([
                ':m' => $messageid,
                ':u' => $util ? 'true' : 'false',
                ':c' => ($comentario === '') ? null : \core_text::substr($comentario, 0, 500),
            ]);

            return true;

        } catch (\Throwable $e) {
            debugging('local_helizllama: fallo al guardar la valoración: '
                . $e->getMessage(), DEBUG_DEVELOPER);
            return false;
        }
    }

    /**
     * Traduce el rol de Moodle al vocabulario del esquema.
     */
    public static function rol_desde_contexto(\context $context): string {
        if (has_capability('moodle/site:config', \context_system::instance())) {
            return 'manager';
        }
        if (has_capability('local/helizllama:viewteacherfaq', $context)) {
            return 'editingteacher';
        }
        return 'student';
    }
}
