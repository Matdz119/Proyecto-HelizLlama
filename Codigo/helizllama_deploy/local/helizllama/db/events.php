<?php
defined('MOODLE_INTERNAL') || die();

// Todo lo que cambia el material de un curso. El observador solo encola una
// tarea: quien edita no espera a la indexación.
$observers = [];
foreach ([
    '\core\event\course_module_created',
    '\core\event\course_module_updated',
    '\core\event\course_module_deleted',
    '\core\event\course_section_updated',
    '\core\event\course_section_deleted',
    '\core\event\course_restored',
    '\mod_forum\event\discussion_created',
    '\mod_forum\event\discussion_deleted',
    '\mod_forum\event\post_created',
    '\mod_forum\event\post_updated',
    '\mod_forum\event\post_deleted',
    '\mod_book\event\chapter_created',
    '\mod_book\event\chapter_updated',
    '\mod_book\event\chapter_deleted',
] as $evento) {
    $observers[] = [
        'eventname' => $evento,
        'callback' => '\local_helizllama\local\indexacion::contenido_cambiado',
    ];
}
