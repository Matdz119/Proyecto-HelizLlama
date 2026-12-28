<?php
defined('MOODLE_INTERNAL') || die();

if ($hassiteconfig) {
    $settings = new admin_settingpage(
        'local_helizllama',
        get_string('pluginname', 'local_helizllama')
    );
    $ADMIN->add('localplugins', $settings);

    // ------------------------------------------------- modo y orquestador --

    $settings->add(new admin_setting_heading(
        'local_helizllama/orqheading',
        get_string('settings_orqheading', 'local_helizllama'),
        get_string('settings_orqheading_desc', 'local_helizllama')
    ));

    $settings->add(new admin_setting_configselect(
        'local_helizllama/modo',
        get_string('settings_modo', 'local_helizllama'),
        get_string('settings_modo_desc', 'local_helizllama'),
        'directo',
        [
            'directo' => get_string('settings_modo_directo', 'local_helizllama'),
            'orquestador' => get_string('settings_modo_orquestador', 'local_helizllama'),
        ]
    ));

    $settings->add(new admin_setting_configtext(
        'local_helizllama/orq_url',
        get_string('settings_orqurl', 'local_helizllama'),
        get_string('settings_orqurl_desc', 'local_helizllama'),
        'http://orquestador:8000',
        PARAM_URL
    ));

    $settings->add(new admin_setting_configpasswordunmask(
        'local_helizllama/orq_clave',
        get_string('settings_orqclave', 'local_helizllama'),
        get_string('settings_orqclave_desc', 'local_helizllama'),
        ''
    ));

    $settings->add(new admin_setting_configtext(
        'local_helizllama/orq_timeout',
        get_string('settings_orqtimeout', 'local_helizllama'),
        get_string('settings_orqtimeout_desc', 'local_helizllama'),
        '150',
        PARAM_INT
    ));

    $settings->add(new admin_setting_heading(
        'local_helizllama/pgheading',
        get_string('settings_pgheading', 'local_helizllama'),
        get_string('settings_pgheading_desc', 'local_helizllama')
    ));

    $settings->add(new admin_setting_configcheckbox(
        'local_helizllama/persist_enabled',
        get_string('settings_persist', 'local_helizllama'),
        get_string('settings_persist_desc', 'local_helizllama'),
        0
    ));

    $settings->add(new admin_setting_configtext(
        'local_helizllama/pghost',
        get_string('settings_pghost', 'local_helizllama'),
        '',
        'localhost',
        PARAM_HOST
    ));

    $settings->add(new admin_setting_configtext(
        'local_helizllama/pgport',
        get_string('settings_pgport', 'local_helizllama'),
        '',
        '5432',
        PARAM_INT
    ));

    $settings->add(new admin_setting_configtext(
        'local_helizllama/pgdbname',
        get_string('settings_pgdbname', 'local_helizllama'),
        '',
        'helizllama',
        PARAM_ALPHANUMEXT
    ));

    $settings->add(new admin_setting_configtext(
        'local_helizllama/pguser',
        get_string('settings_pguser', 'local_helizllama'),
        '',
        'heliz_assistant_svc',
        PARAM_ALPHANUMEXT
    ));

    // configpasswordunmask oculta el valor en pantalla y lo cifra en la
    // configuracion de Moodle; no se expone en los logs de administracion.
    $settings->add(new admin_setting_configpasswordunmask(
        'local_helizllama/pgpass',
        get_string('settings_pgpass', 'local_helizllama'),
        get_string('settings_pgpass_desc', 'local_helizllama'),
        ''
    ));

    $settings->add(new admin_setting_heading(
        'local_helizllama/cryptoheading',
        get_string('settings_cryptoheading', 'local_helizllama'),
        get_string('settings_cryptoheading_desc', 'local_helizllama')
    ));

    $settings->add(new admin_setting_configpasswordunmask(
        'local_helizllama/hmac_salt',
        get_string('settings_hmacsalt', 'local_helizllama'),
        get_string('settings_hmacsalt_desc', 'local_helizllama'),
        ''
    ));

    $settings->add(new admin_setting_configpasswordunmask(
        'local_helizllama/crypto_key',
        get_string('settings_cryptokey', 'local_helizllama'),
        get_string('settings_cryptokey_desc', 'local_helizllama'),
        ''
    ));

    // ------------------------------------------------------- RAG e IA local --

    $settings->add(new admin_setting_heading(
        'local_helizllama/ragheading',
        get_string('settings_ragheading', 'local_helizllama'),
        get_string('settings_ragheading_desc', 'local_helizllama')
    ));

    $settings->add(new admin_setting_configcheckbox(
        'local_helizllama/rag_enabled',
        get_string('settings_ragenabled', 'local_helizllama'),
        get_string('settings_ragenabled_desc', 'local_helizllama'),
        0
    ));

    $settings->add(new admin_setting_configtext(
        'local_helizllama/ollamaurl',
        get_string('settings_ollamaurl', 'local_helizllama'),
        get_string('settings_ollamaurl_desc', 'local_helizllama'),
        'http://127.0.0.1:11434',
        PARAM_URL
    ));

    $settings->add(new admin_setting_configtext(
        'local_helizllama/embedmodel',
        get_string('settings_embedmodel', 'local_helizllama'),
        get_string('settings_embedmodel_desc', 'local_helizllama'),
        'bge-m3:latest',
        PARAM_TEXT
    ));

    $settings->add(new admin_setting_configtext(
        'local_helizllama/embeddim',
        get_string('settings_embeddim', 'local_helizllama'),
        get_string('settings_embeddim_desc', 'local_helizllama'),
        '1024',
        PARAM_INT
    ));

    $settings->add(new admin_setting_configtext(
        'local_helizllama/chatmodel',
        get_string('settings_chatmodel', 'local_helizllama'),
        get_string('settings_chatmodel_desc', 'local_helizllama'),
        'mistral:latest',
        PARAM_TEXT
    ));

    $settings->add(new admin_setting_configtext(
        'local_helizllama/rag_k',
        get_string('settings_ragk', 'local_helizllama'),
        get_string('settings_ragk_desc', 'local_helizllama'),
        '5',
        PARAM_INT
    ));

    $settings->add(new admin_setting_configtext(
        'local_helizllama/rag_umbral',
        get_string('settings_ragumbral', 'local_helizllama'),
        get_string('settings_ragumbral_desc', 'local_helizllama'),
        '0.65',
        PARAM_FLOAT
    ));

    $settings->add(new admin_setting_configtext(
        'local_helizllama/rag_temperatura',
        get_string('settings_ragtemp', 'local_helizllama'),
        get_string('settings_ragtemp_desc', 'local_helizllama'),
        '0.2',
        PARAM_FLOAT
    ));

    $settings->add(new admin_setting_configtext(
        'local_helizllama/rag_maxtokens',
        get_string('settings_ragmaxtokens', 'local_helizllama'),
        get_string('settings_ragmaxtokens_desc', 'local_helizllama'),
        '500',
        PARAM_INT
    ));

    $settings->add(new admin_setting_configtext(
        'local_helizllama/embedtimeout',
        get_string('settings_embedtimeout', 'local_helizllama'),
        get_string('settings_embedtimeout_desc', 'local_helizllama'),
        '60',
        PARAM_INT
    ));

    $settings->add(new admin_setting_configtext(
        'local_helizllama/chattimeout',
        get_string('settings_chattimeout', 'local_helizllama'),
        get_string('settings_chattimeout_desc', 'local_helizllama'),
        '120',
        PARAM_INT
    ));

    $settings->add(new admin_setting_configtext(
        'local_helizllama/rag_numctx',
        get_string('settings_ragnumctx', 'local_helizllama'),
        get_string('settings_ragnumctx_desc', 'local_helizllama'),
        '8192',
        PARAM_INT
    ));

    $settings->add(new admin_setting_configtextarea(
        'local_helizllama/rag_marcadores',
        get_string('settings_ragmarcadores', 'local_helizllama'),
        get_string('settings_ragmarcadores_desc', 'local_helizllama'),
        '',
        PARAM_RAW
    ));

    $settings->add(new admin_setting_configtextarea(
        'local_helizllama/rag_prompt',
        get_string('settings_ragprompt', 'local_helizllama'),
        get_string('settings_ragprompt_desc', 'local_helizllama'),
        '',
        PARAM_RAW
    ));
}
