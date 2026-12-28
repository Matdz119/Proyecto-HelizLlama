// Botón «Actualizar material» del bloque: inicia la indexación y sigue su estado.
define('block_helizllama/indexar', ['core/str'], function(Str) {

    var INTERVALO = 3000;
    var MAX_CONSULTAS = 400; // 20 minutos.

    var pedir = function(cfg, jobid) {
        var datos = new URLSearchParams({courseid: cfg.courseid, sesskey: cfg.sesskey});
        if (jobid) {
            datos.append('jobid', jobid);
        }
        return fetch(M.cfg.wwwroot + '/blocks/helizllama/indexar.php', {
            method: 'POST', body: datos, credentials: 'same-origin'
        }).then(function(r) {
            if (!r.ok) {
                throw new Error(r.status);
            }
            return r.json();
        }).then(function(d) {
            if (!d.jobid) {
                throw new Error('respuesta');
            }
            return d;
        });
    };

    var init = function(cfg) {
        var boton = document.getElementById('block_helizllama_index_btn');
        var estado = document.getElementById('block_helizllama_index_status');
        if (!boton || !estado) {
            return;
        }
        Str.get_strings(['index_running', 'index_done', 'index_failed', 'index_error', 'index_slow'].map(
            function(k) {
                return {key: k, component: 'block_helizllama'};
            })).then(function(s) {

            var terminar = function(texto) {
                estado.textContent = texto;
                boton.disabled = false;
            };
            var seguir = function(jobid, n) {
                if (n >= MAX_CONSULTAS) {
                    terminar(s[4]);
                    return;
                }
                setTimeout(function() {
                    pedir(cfg, jobid).then(function(d) {
                        if (d.status === 'completed') {
                            terminar(s[1]);
                        } else if (d.status === 'failed') {
                            terminar(s[2]);
                        } else {
                            seguir(jobid, n + 1);
                        }
                        return null;
                    }).catch(function() {
                        terminar(s[3]);
                    });
                }, INTERVALO);
            };

            boton.addEventListener('click', function() {
                boton.disabled = true;
                estado.textContent = s[0];
                pedir(cfg).then(function(d) {
                    seguir(d.jobid, 0);
                    return null;
                }).catch(function() {
                    terminar(s[3]);
                });
            });
            return null;
        }).catch(function() {
            return null;
        });
    };

    return {init: init};
});
