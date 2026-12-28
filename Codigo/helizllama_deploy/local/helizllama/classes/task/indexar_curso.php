<?php
namespace local_helizllama\task;

defined('MOODLE_INTERNAL') || die();

use local_helizllama\local\indexacion;
use local_helizllama\local\orquestador;

/** Pide al orquestador que actualice un curso. Si falla, Moodle la reintenta. */
class indexar_curso extends \core\task\adhoc_task {

    public function get_name() {
        return get_string('task_indexar', 'local_helizllama');
    }

    public function execute() {
        $courseid = (int)$this->get_custom_data()->courseid;
        if (!indexacion::curso_activo($courseid)) {
            return;
        }
        $r = orquestador::indexar(orquestador::SISTEMA, $courseid, 'manager', true);
        if ($r === null) {
            throw new \moodle_exception('orq_nodisponible', 'local_helizllama');
        }
        mtrace("Curso {$courseid}: trabajo {$r['job_id']} ({$r['status']})");
        if ($r['status'] === 'already_running') {
            // Esa indexación pudo empezar antes de este cambio: se repite.
            indexacion::encolar($courseid, 120);
        }
    }
}
