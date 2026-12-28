<?php
namespace local_helizllama\local;

defined('MOODLE_INTERNAL') || die();

/**
 * Decide qué cursos se indexan y cuándo.
 *
 * Solo se indexan los cursos donde el docente puso el bloque del asistente.
 */
class indexacion {

    /** Segundos de espera: varias ediciones seguidas producen una sola indexación. */
    const ESPERA = 60;

    /** @return int[] ids de los cursos con el bloque del asistente. */
    public static function cursos(): array {
        global $DB;
        return array_map('intval', $DB->get_fieldset_sql(
            "SELECT DISTINCT x.instanceid
               FROM {block_instances} b
               JOIN {context} x ON x.id = b.parentcontextid AND x.contextlevel = :nivel
              WHERE b.blockname = 'helizllama' AND x.instanceid <> :sitio
           ORDER BY x.instanceid",
            ['nivel' => CONTEXT_COURSE, 'sitio' => SITEID]));
    }

    public static function curso_activo(int $courseid): bool {
        global $DB;
        return $courseid != SITEID && orquestador::habilitado()
            && $DB->record_exists_sql(
                "SELECT 1 FROM {block_instances} b
                   JOIN {context} x ON x.id = b.parentcontextid
                  WHERE b.blockname = 'helizllama' AND x.contextlevel = :nivel AND x.instanceid = :curso",
                ['nivel' => CONTEXT_COURSE, 'curso' => $courseid]);
    }

    /** Observador. Nunca lanza: un fallo aquí no debe impedir editar el curso. */
    public static function contenido_cambiado(\core\event\base $evento): void {
        try {
            if (self::curso_activo((int)$evento->courseid)) {
                self::encolar((int)$evento->courseid);
            }
        } catch (\Throwable $e) {
            debugging('local_helizllama: no se pudo encolar la indexación: '
                . $e->getMessage(), DEBUG_DEVELOPER);
        }
    }

    /** Encola el curso; si ya estaba en espera, solo retrasa esa tarea. */
    public static function encolar(int $courseid, int $espera = self::ESPERA): void {
        $tarea = new \local_helizllama\task\indexar_curso();
        $tarea->set_custom_data(['courseid' => $courseid]);
        $tarea->set_next_run_time(time() + $espera);
        \core\task\manager::reschedule_or_queue_adhoc_task($tarea);
    }
}
