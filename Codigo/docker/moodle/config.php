<?php  // Configuracion del Moodle en contenedor. Las claves llegan por variables de entorno.
unset($CFG);
global $CFG;
$CFG = new stdClass();

$CFG->dbtype    = 'mariadb';
$CFG->dblibrary = 'native';
$CFG->dbhost    = 'moodle-db';
$CFG->dbname    = 'moodle';
$CFG->dbuser    = 'moodle';
$CFG->dbpass    = getenv('MOODLE_DB_PASS');
$CFG->prefix    = 'mdl_';
$CFG->dboptions = ['dbpersist' => 0, 'dbport' => 3306, 'dbsocket' => '',
                   'dbcollation' => 'utf8mb4_unicode_ci'];

$CFG->wwwroot  = getenv('MOODLE_WWWROOT') ?: 'http://localhost:8081';
$CFG->dataroot = '/var/www/moodledata';
$CFG->admin    = 'admin';
$CFG->directorypermissions = 02777;

// La misma zona horaria que usa el orquestador (ZONA_HORARIA en .env).
$CFG->timezone = getenv('ZONA_HORARIA') ?: 'America/Guayaquil';

// Es una copia: no debe enviar correos a los usuarios reales.
$CFG->noemailever = true;

// El plugin usa la base vectorial y el orquestador de los contenedores.
$CFG->forced_plugin_settings = [
    'local_helizllama' => [
        'pghost' => 'pgvector', 'pgport' => '5432',
        'orq_url' => 'http://orquestador:8000',
        'orq_clave' => (string)getenv('ORQ_TOKEN_CLAVE'),
    ],
];

require_once(__DIR__ . '/lib/setup.php');
