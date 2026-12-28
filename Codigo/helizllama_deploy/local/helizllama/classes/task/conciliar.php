<?php
namespace local_helizllama\task;

defined('MOODLE_INTERNAL') || die();

use local_helizllama\local\indexacion;
use local_helizllama\local\orquestador;

/** Revisión diaria de todos los cursos con el asistente. */
class conciliar extends \core\task\scheduled_task {

    public function get_name() {
        return get_string('task_conciliar', 'local_helizllama');
    }

    public function execute() {
        if (!orquestador::habilitado()) {
            mtrace('El modo orquestador está desactivado.');
            return;
        }
        foreach (indexacion::cursos() as $courseid) {
            indexacion::encolar($courseid, 0);
            mtrace("Curso {$courseid} en cola.");
        }
    }
}
