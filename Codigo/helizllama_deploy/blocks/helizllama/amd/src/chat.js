// Chat para block_helizllama. Pregunta a ajax.php, que resuelve con el núcleo
// RAG (local_helizllama/classes/local/rag_service.php) y degrada al FAQ fijo
// (faq_service.php) si el modelo o la base no responden.
//
// No usa core/modal: un modal monta un backdrop que bloquea la página, y el
// asistente debe quedar abierto mientras se navega el curso.
//
// Todo el estilo vive en styles.css y se apoya en las variables --bs-* del tema
// de Moodle, así que el panel hereda colores y modo oscuro automáticamente.
define(['core/str'], function(Str) {

    var PANEL_ID = 'helizllama_panel';
    var FAB_ID = 'helizllama_fab';
    var MAX_CHARS = 1000;

    var el = function(tag, cls, text) {
        var node = document.createElement(tag);
        if (cls) {
            node.className = cls;
        }
        if (text !== undefined) {
            node.textContent = text;
        }
        return node;
    };

    var horaActual = function() {
        var d = new Date();
        return d.getHours().toString().padStart(2, '0') + ':' +
               d.getMinutes().toString().padStart(2, '0');
    };

    var limpiarEstadoVacio = function(log) {
        var vacio = log.querySelector('.helizllama-empty');
        if (vacio) {
            vacio.remove();
        }
    };

    /**
     * Añade un mensaje. El texto siempre se inserta con textContent, nunca con
     * innerHTML: cuando el modelo real responda, una respuesta con <script> se
     * mostrará como texto en vez de ejecutarse.
     */
    var añadirMensaje = function(panel, quien, texto, fuentes, etiquetaFuentes,
                                 valoracion) {
        var log = panel.querySelector('.helizllama-log');
        limpiarEstadoVacio(log);

        var esUsuario = (quien === 'user');
        var fila = el('div', 'helizllama-row ' + (esUsuario ? 'is-user' : 'is-assistant'));

        var avatar = el('div', 'helizllama-avatar');
        avatar.innerHTML = '<i class="fa ' + (esUsuario ? 'fa-user' : 'fa-comments') +
            '" aria-hidden="true"></i>';

        var burbuja = el('div', 'helizllama-bubble');
        burbuja.appendChild(document.createTextNode(texto));

        // Procedencia de la respuesta: sin ella el estudiante no puede
        // comprobar nada. El título va por textContent y la URL por setAttribute,
        // nunca por innerHTML, porque ambos vienen de la base de datos.
        if (fuentes && fuentes.length) {
            var caja = el('div', 'helizllama-sources');
            caja.appendChild(el('div', 'helizllama-sources-title', etiquetaFuentes));
            fuentes.forEach(function(f) {
                var a = el('a', 'helizllama-source');
                a.textContent = f.title;
                a.setAttribute('href', f.url);
                a.setAttribute('target', '_blank');
                a.setAttribute('rel', 'noopener noreferrer');
                if (f.type) {
                    a.setAttribute('title', f.type);
                }
                caja.appendChild(a);
            });
            burbuja.appendChild(caja);
        }

        // Solo se ofrece valorar lo que quedó guardado y con un id real.
        if (valoracion && valoracion.messageid) {
            burbuja.appendChild(cajaValoracion(
                valoracion.cfg, valoracion.strs, valoracion.messageid));
        }

        burbuja.appendChild(el('span', 'helizllama-time', horaActual()));

        fila.appendChild(avatar);
        fila.appendChild(burbuja);
        log.appendChild(fila);
        log.scrollTop = log.scrollHeight;

        return fila;
    };

    var mostrarEscribiendo = function(panel) {
        var log = panel.querySelector('.helizllama-log');
        limpiarEstadoVacio(log);

        var fila = el('div', 'helizllama-row is-assistant helizllama-pending');
        var avatar = el('div', 'helizllama-avatar');
        avatar.innerHTML = '<i class="fa fa-comments" aria-hidden="true"></i>';

        var burbuja = el('div', 'helizllama-bubble');
        var puntos = el('div', 'helizllama-typing');
        puntos.appendChild(el('span'));
        puntos.appendChild(el('span'));
        puntos.appendChild(el('span'));
        burbuja.appendChild(puntos);

        fila.appendChild(avatar);
        fila.appendChild(burbuja);
        log.appendChild(fila);
        log.scrollTop = log.scrollHeight;

        return fila;
    };

    var ask = function(cfg, question) {
        var formdata = new FormData();
        formdata.append('sesskey', cfg.sesskey);
        formdata.append('courseid', cfg.courseid);
        formdata.append('question', question);

        return fetch(M.cfg.wwwroot + '/blocks/helizllama/ajax.php', {
            method: 'POST',
            credentials: 'same-origin',
            body: formdata
        }).then(function(response) {
            // El servidor devuelve {error: "..."} con 429 (límite de peticiones)
            // o 400 (pregunta demasiado larga); ese texto sí se le muestra al
            // usuario porque es accionable.
            return response.json().catch(function() {
                throw new Error('Respuesta no válida');
            });
        }).then(function(data) {
            return {
                answer: data.error ? data.error : data.answer,
                sources: data.error ? [] : (data.sources || []),
                // Null cuando la persistencia está apagada: sin id guardado no
                // hay nada que valorar, y los botones no se dibujan.
                messageid: data.error ? null : (data.messageid || null)
            };
        });
    };

    /**
     * Envía la valoración de una respuesta.
     *
     * Si falla no se le dice nada al usuario más allá de rehabilitar los
     * botones: perder un voto no es algo que él pueda arreglar.
     */
    var valorar = function(cfg, messageid, util) {
        var formdata = new FormData();
        formdata.append('sesskey', cfg.sesskey);
        formdata.append('courseid', cfg.courseid);
        formdata.append('messageid', messageid);
        formdata.append('useful', util ? 1 : 0);

        return fetch(M.cfg.wwwroot + '/blocks/helizllama/feedback.php', {
            method: 'POST',
            credentials: 'same-origin',
            body: formdata
        }).then(function(response) {
            return response.json();
        }).then(function(data) {
            return !!data.saved;
        });
    };

    /**
     * Botones de «me sirvió / no me sirvió» para una respuesta.
     *
     * Llenan rag_dialogue.message_feedback, que es lo que alimenta la métrica
     * de utilidad: sin este par de botones esa columna vale cero siempre.
     */
    var cajaValoracion = function(cfg, strs, messageid) {
        var caja = el('div', 'helizllama-feedback');
        caja.appendChild(el('span', 'helizllama-feedback-q', strs.feedbackq));

        var botones = [
            {util: true, icono: 'fa-thumbs-o-up', etiqueta: strs.feedbackyes},
            {util: false, icono: 'fa-thumbs-o-down', etiqueta: strs.feedbackno}
        ];

        botones.forEach(function(b) {
            var btn = el('button', 'helizllama-feedback-btn');
            btn.type = 'button';
            btn.setAttribute('aria-label', b.etiqueta);
            btn.setAttribute('title', b.etiqueta);
            btn.innerHTML = '<i class="fa ' + b.icono + '" aria-hidden="true"></i>';

            btn.addEventListener('click', function() {
                // Se bloquean los dos: el voto es uno por respuesta.
                caja.querySelectorAll('.helizllama-feedback-btn').forEach(
                    function(otro) {
                        otro.disabled = true;
                    });
                btn.classList.add('is-chosen');

                valorar(cfg, messageid, b.util).then(function(ok) {
                    caja.textContent = ok ? strs.feedbackthanks : strs.feedbackfail;
                    return null;
                }).catch(function() {
                    caja.textContent = strs.feedbackfail;
                    return null;
                });
            });

            caja.appendChild(btn);
        });

        return caja;
    };

    var construirPanel = function(cfg, strs) {
        var panel = el('div', 'helizllama-panel');
        panel.id = PANEL_ID;
        panel.setAttribute('role', 'dialog');
        panel.setAttribute('aria-label', strs.modaltitle);

        // --- Cabecera ---
        var header = el('div', 'helizllama-header');

        var hAvatar = el('div', 'helizllama-header-avatar');
        hAvatar.innerHTML = '<i class="fa fa-comments" aria-hidden="true"></i>';

        var hText = el('div', 'helizllama-header-text');
        hText.appendChild(el('div', 'helizllama-header-title', strs.pluginname));
        var sub = el('div', 'helizllama-header-sub');
        sub.appendChild(el('span', 'helizllama-dot'));
        sub.appendChild(document.createTextNode(strs.roleindicator));
        hText.appendChild(sub);

        var cerrar = el('button', 'helizllama-close');
        cerrar.type = 'button';
        cerrar.setAttribute('aria-label', strs.close);
        cerrar.innerHTML = '<i class="fa fa-times" aria-hidden="true"></i>';

        header.appendChild(hAvatar);
        header.appendChild(hText);
        header.appendChild(cerrar);

        // --- Conversación, con estado inicial y sugerencias ---
        var log = el('div', 'helizllama-log');
        log.setAttribute('aria-live', 'polite');

        var vacio = el('div', 'helizllama-empty');
        var icono = el('div', 'helizllama-empty-icon');
        icono.innerHTML = '<i class="fa fa-comments-o" aria-hidden="true"></i>';
        vacio.appendChild(icono);
        vacio.appendChild(el('div', 'helizllama-empty-text', strs.emptystate));

        var chips = el('div', 'helizllama-chips');
        var sugerencias = cfg.isteacher
            ? [strs.chip_teacher1, strs.chip_teacher2]
            : [strs.chip_student1, strs.chip_student2];
        sugerencias.forEach(function(texto) {
            var chip = el('button', 'helizllama-chip', texto);
            chip.type = 'button';
            chip.dataset.pregunta = texto;
            chips.appendChild(chip);
        });
        vacio.appendChild(chips);
        log.appendChild(vacio);

        // --- Pie con el campo de texto ---
        var footer = el('div', 'helizllama-footer');
        var fila = el('div', 'helizllama-inputrow');

        var input = el('textarea', 'helizllama-input');
        input.rows = 1;
        input.placeholder = strs.placeholder;
        input.setAttribute('aria-label', strs.placeholder);
        input.maxLength = MAX_CHARS;

        var enviar = el('button', 'helizllama-send');
        enviar.type = 'button';
        enviar.setAttribute('aria-label', strs.send);
        enviar.innerHTML = '<i class="fa fa-paper-plane" aria-hidden="true"></i>';

        fila.appendChild(input);
        fila.appendChild(enviar);
        footer.appendChild(fila);

        var contador = el('div', 'helizllama-counter', '0/' + MAX_CHARS);
        footer.appendChild(contador);

        panel.appendChild(header);
        panel.appendChild(log);
        panel.appendChild(footer);
        document.body.appendChild(panel);

        // --- Comportamiento ---
        var enviando = false;

        var enviarActual = function() {
            var pregunta = input.value.trim();
            if (!pregunta || enviando) {
                return;
            }

            enviando = true;
            enviar.disabled = true;
            añadirMensaje(panel, 'user', pregunta);
            input.value = '';
            input.style.height = 'auto';
            contador.textContent = '0/' + MAX_CHARS;
            contador.classList.remove('is-over');

            var pendiente = mostrarEscribiendo(panel);

            ask(cfg, pregunta).then(function(respuesta) {
                pendiente.remove();
                añadirMensaje(panel, 'assistant', respuesta.answer,
                    respuesta.sources, strs.sources,
                    {cfg: cfg, strs: strs, messageid: respuesta.messageid});
                return null;
            }).catch(function() {
                pendiente.remove();
                añadirMensaje(panel, 'assistant', strs.errorgeneric);
            }).then(function() {
                enviando = false;
                enviar.disabled = false;
                input.focus();
                return null;
            });
        };

        enviar.addEventListener('click', enviarActual);

        input.addEventListener('keydown', function(e) {
            // Enter envía; Shift+Enter hace salto de línea, como en cualquier chat.
            if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault();
                enviarActual();
            }
        });

        input.addEventListener('input', function() {
            input.style.height = 'auto';
            input.style.height = Math.min(input.scrollHeight, 96) + 'px';
            var n = input.value.length;
            contador.textContent = n + '/' + MAX_CHARS;
            contador.classList.toggle('is-over', n >= MAX_CHARS);
        });

        chips.addEventListener('click', function(e) {
            var chip = e.target.closest('.helizllama-chip');
            if (chip) {
                input.value = chip.dataset.pregunta;
                enviarActual();
            }
        });

        cerrar.addEventListener('click', function() {
            alternar(panel, false);
        });

        // Escape cierra, que es lo que espera cualquiera con un panel abierto.
        panel.addEventListener('keydown', function(e) {
            if (e.key === 'Escape') {
                alternar(panel, false);
            }
        });

        return panel;
    };

    var alternar = function(panel, abrir) {
        var fab = document.getElementById(FAB_ID);
        panel.classList.toggle('helizllama-open', abrir);
        if (fab) {
            fab.setAttribute('aria-expanded', abrir ? 'true' : 'false');
        }
        if (abrir) {
            var input = panel.querySelector('.helizllama-input');
            if (input) {
                input.focus();
            }
        } else if (fab) {
            fab.focus();
        }
    };

    var construirFab = function(strs) {
        var fab = el('button', 'helizllama-fab');
        fab.type = 'button';
        fab.id = FAB_ID;
        fab.setAttribute('aria-label', strs.opentitle);
        fab.setAttribute('title', strs.opentitle);
        fab.setAttribute('aria-expanded', 'false');
        fab.setAttribute('aria-controls', PANEL_ID);
        fab.innerHTML =
            '<i class="fa fa-comments helizllama-fab-open" aria-hidden="true"></i>' +
            '<i class="fa fa-chevron-down helizllama-fab-close" aria-hidden="true"></i>';
        document.body.appendChild(fab);
        return fab;
    };

    var init = function(cfg) {
        if (document.getElementById(FAB_ID)) {
            return;
        }

        var roleKey = cfg.isteacher ? 'roleindicator_teacher' : 'roleindicator_student';
        var claves = [
            'pluginname', 'modaltitle', 'placeholder', 'send', 'errorgeneric',
            'opentitle', 'emptystate', 'chip_student1', 'chip_student2',
            'chip_teacher1', 'chip_teacher2', roleKey
        ].map(function(key) {
            return {key: key, component: 'block_helizllama'};
        });
        claves.push({key: 'closebuttontitle', component: 'moodle'});
        ['rag_sources', 'rag_feedback_q', 'rag_feedback_yes', 'rag_feedback_no',
            'rag_feedback_thanks', 'rag_feedback_fail'].forEach(function(key) {
            claves.push({key: key, component: 'local_helizllama'});
        });

        Str.get_strings(claves).then(function(s) {
            var strs = {
                pluginname: s[0],
                modaltitle: s[1],
                placeholder: s[2],
                send: s[3],
                errorgeneric: s[4],
                opentitle: s[5],
                emptystate: s[6],
                chip_student1: s[7],
                chip_student2: s[8],
                chip_teacher1: s[9],
                chip_teacher2: s[10],
                roleindicator: s[11],
                close: s[12],
                sources: s[13],
                feedbackq: s[14],
                feedbackyes: s[15],
                feedbackno: s[16],
                feedbackthanks: s[17],
                feedbackfail: s[18]
            };

            var fab = construirFab(strs);
            var panel = construirPanel(cfg, strs);

            fab.addEventListener('click', function() {
                alternar(panel, !panel.classList.contains('helizllama-open'));
            });

            var blockbtn = document.getElementById('block_helizllama_open_btn');
            if (blockbtn) {
                blockbtn.addEventListener('click', function() {
                    alternar(panel, true);
                });
            }
            return null;
        }).catch(function() {
            return null;
        });
    };

    return {
        init: init
    };
});
