<?php
defined('MOODLE_INTERNAL') || die();

$plugin->component = 'block_helizllama';
$plugin->version   = 2026122700;
$plugin->requires  = 2024100100; // Moodle 4.5+
$plugin->maturity  = MATURITY_ALPHA;
$plugin->release   = '0.6.0';
$plugin->dependencies = [
    'local_helizllama' => 2026122700,
];
