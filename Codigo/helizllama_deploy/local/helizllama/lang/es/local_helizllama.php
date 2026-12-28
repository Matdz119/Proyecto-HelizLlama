<?php
defined('MOODLE_INTERNAL') || die();

$string['pluginname'] = 'HelizLlama (lógica del asistente)';
$string['helizllama:use'] = 'Usar el asistente HelizLlama';
$string['helizllama:viewteacherfaq'] = 'Ver respuestas rápidas orientadas a docentes';
$string['fallback_answer'] = 'Todavía no tengo información sobre eso. Este asistente está en una etapa de prueba (sin IA conectada todavía) — las respuestas reales basadas en el curso llegarán cuando se integre el backend RAG.';
$string['ratelimited'] = 'Has enviado demasiadas preguntas seguidas. Espera un momento antes de volver a intentarlo.';
$string['questiontoolong'] = 'La pregunta es demasiado larga. Resúmela en menos de 1000 caracteres.';
$string['event_question_asked'] = 'Pregunta enviada al asistente';

$string['settings_pgheading'] = 'Conexión con PostgreSQL';
$string['settings_pgheading_desc'] = 'Base del RAG donde se guardan las conversaciones. Es independiente de la base de Moodle (MariaDB).';
$string['settings_persist'] = 'Guardar conversaciones';
$string['settings_persist_desc'] = 'Si se desactiva, el asistente sigue respondiendo pero no registra nada en PostgreSQL.';
$string['settings_pghost'] = 'Servidor';
$string['settings_pgport'] = 'Puerto';
$string['settings_pgdbname'] = 'Base de datos';
$string['settings_pguser'] = 'Usuario';
$string['settings_pgpass'] = 'Contraseña';
$string['settings_pgpass_desc'] = 'Corresponde a ASSISTANT_PASS en el archivo de credenciales del servidor.';
$string['settings_cryptoheading'] = 'Claves criptográficas';
$string['settings_cryptoheading_desc'] = 'Si cambias estos valores, lo ya guardado deja de poder descifrarse. Guárdalos en un lugar seguro antes de continuar.';
$string['settings_hmacsalt'] = 'Sal HMAC-SHA256';
$string['settings_hmacsalt_desc'] = 'Anonimiza el identificador del usuario en una sola vía. Corresponde a HMAC_SALT.';
$string['settings_cryptokey'] = 'Clave de cifrado AES-256';
$string['settings_cryptokey_desc'] = 'Cifra el contenido de los mensajes en doble vía. Corresponde a CRYPTO_KEY.';

// --- RAG e IA local ---
$string['settings_ragheading'] = 'Recuperación aumentada (RAG) e IA local';
$string['settings_ragheading_desc'] = 'Con esto desactivado el asistente responde con el FAQ fijo por rol. Al activarlo busca en el material indexado del curso y redacta la respuesta con el modelo local. Si algo falla (Ollama caído, curso sin indexar) vuelve solo al FAQ: vale más una respuesta pobre que un chat roto.';
$string['settings_ragenabled'] = 'Activar RAG';
$string['settings_ragenabled_desc'] = 'Requiere que el curso esté indexado con el indexador del servidor.';
$string['settings_ollamaurl'] = 'URL de Ollama';
$string['settings_ollamaurl_desc'] = 'Sin el sufijo /v1. Por ejemplo http://127.0.0.1:11434. Si la IP es privada puede que tengas que ajustar curlsecurityblockedhosts en los ajustes del sitio.';
$string['settings_embedmodel'] = 'Modelo de embeddings';
$string['settings_embedmodel_desc'] = 'Debe ser el MISMO con el que se indexó. Indexar con uno y consultar con otro produce resultados sin sentido, porque los vectores viven en espacios distintos.';
$string['settings_embeddim'] = 'Dimensiones del embedding';
$string['settings_embeddim_desc'] = 'Debe coincidir con la columna vector(N) del esquema. BGE-M3 produce 1024.';
$string['settings_chatmodel'] = 'Modelo de generación';
$string['settings_chatmodel_desc'] = 'El que redacta la respuesta a partir del material recuperado.';
$string['settings_ragk'] = 'Fragmentos a recuperar';
$string['settings_ragk_desc'] = 'Con menos de 3 se pierde contexto si la respuesta está repartida; con más de 8 entra ruido que distrae al modelo.';
$string['settings_ragumbral'] = 'Umbral de distancia';
$string['settings_ragumbral_desc'] = 'Distancia coseno máxima aceptada, de 0 a 2. Más bajo es más estricto. Lo que lo supera se descarta, y si no queda nada el asistente declara que no tiene información en vez de improvisar.';
$string['settings_ragtemp'] = 'Temperatura';
$string['settings_ragtemp_desc'] = 'Baja (0.1 a 0.3) para que se ciña al material.';
$string['settings_ragmaxtokens'] = 'Tokens máximos de respuesta';
$string['settings_ragmaxtokens_desc'] = 'Límite de longitud de la respuesta generada.';
$string['settings_embedtimeout'] = 'Tiempo límite del embedding (s)';
$string['settings_embedtimeout_desc'] = 'La primera petición del día puede tardar ~17 s porque Ollama carga el modelo en frío.';
$string['settings_chattimeout'] = 'Tiempo límite de la generación (s)';
$string['settings_chattimeout_desc'] = 'Igual que el anterior: la carga en frío del modelo de chat añade unos 6 s.';
$string['settings_ragprompt'] = 'Plantilla del prompt';
$string['settings_ragprompt_desc'] = 'Déjalo vacío para usar la plantilla por defecto. Marcadores disponibles: {curso}, {contexto}, {pregunta}.';
$string['rag_nocontext'] = 'No tengo esa información en el material del curso.';
$string['rag_sources'] = 'Fuentes';
$string['ragollamaerror'] = 'Error al contactar con el modelo: {$a}';
$string['ragdimmismatch'] = 'El modelo devolvió {$a->got} dimensiones y el esquema espera {$a->expected}. Revisa el modelo de embeddings.';
$string['settings_ragnumctx'] = 'Ventana de contexto (num_ctx)';
$string['settings_ragnumctx_desc'] = 'Se envía a Ollama y gana sobre lo que fije el Modelfile. Si es demasiado pequeña, Ollama trunca el prompt en silencio y lo primero que se pierde es el principio: justo donde van las instrucciones y el material recuperado. Con 5 fragmentos hacen falta al menos 8192. Mistral 7B admite 32768.';
$string['settings_ragmarcadores'] = 'Frases que indican «no sé»';
$string['settings_ragmarcadores_desc'] = 'Una por línea. Si la respuesta contiene alguna, se registra como pregunta sin responder, que es la métrica más valiosa del sistema. Ajústalas si usas un modelo con SYSTEM propio y su redacción de rechazo es distinta. Se compara sin tildes y en minúsculas. Déjalo vacío para usar las de por defecto.';

// Valoración de las respuestas (rag_dialogue.message_feedback).
$string['rag_feedback_q'] = '¿Te sirvió?';
$string['rag_feedback_yes'] = 'Sí, me sirvió';
$string['rag_feedback_no'] = 'No me sirvió';
$string['rag_feedback_thanks'] = 'Gracias por valorar.';
$string['rag_feedback_fail'] = 'No se pudo guardar tu valoración.';

// Orquestador FastAPI.
$string['settings_orqheading'] = 'Modo de funcionamiento';
$string['settings_orqheading_desc'] = 'Elige quién busca en el material y llama al modelo. Se puede cambiar en cualquier momento.';
$string['settings_modo'] = 'Modo';
$string['settings_modo_desc'] = 'Con el orquestador se aplican los controles de contenido y se guardan los tiempos por etapa. En ese modo las conversaciones siempre se guardan y no se usan los ajustes de RAG de más abajo.';
$string['settings_modo_directo'] = 'Directo (el plugin hace todo)';
$string['settings_modo_orquestador'] = 'Orquestador FastAPI';
$string['settings_orqurl'] = 'URL del orquestador';
$string['settings_orqurl_desc'] = 'Sin /v1. Por ejemplo http://orquestador:8000.';
$string['settings_orqclave'] = 'Clave para firmar los tokens';
$string['settings_orqclave_desc'] = 'Mínimo 32 caracteres. Debe ser igual a ORQ_TOKEN_CLAVE en el orquestador.';
$string['settings_orqtimeout'] = 'Tiempo límite del orquestador (s)';
$string['settings_orqtimeout_desc'] = 'Máximo que se espera una respuesta antes de usar las respuestas fijas.';
$string['orq_nodisponible'] = 'El asistente no está disponible en este momento. Inténtalo de nuevo en unos minutos.';
$string['helizllama:index'] = 'Actualizar el material que usa el asistente';
$string['task_indexar'] = 'Actualizar el material de un curso en HelizLlama';
$string['task_conciliar'] = 'Revisión diaria del material de HelizLlama';
