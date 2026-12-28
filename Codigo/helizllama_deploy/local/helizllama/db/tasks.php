<?php
defined('MOODLE_INTERNAL') || die();

$tasks = [
    [
        // Recoge lo que los eventos no hayan captado.
        'classname' => 'local_helizllama\task\conciliar',
        'blocking' => 0,
        'minute' => 'R',
        'hour' => '3',
        'day' => '*',
        'month' => '*',
        'dayofweek' => '*',
    ],
];
