<?php
defined('MOODLE_INTERNAL') || die();

$string['pluginname'] = 'HelizLlama (assistant logic)';
$string['helizllama:use'] = 'Use the HelizLlama assistant';
$string['helizllama:viewteacherfaq'] = 'See teacher-oriented quick answers';
$string['fallback_answer'] = 'I don\'t have information about that yet. This assistant is still in a placeholder stage (no AI connected) — the real course-aware answers will arrive once the RAG backend is integrated.';
$string['ratelimited'] = 'You have sent too many questions in a row. Please wait a moment before trying again.';
$string['questiontoolong'] = 'That question is too long. Please shorten it to under 1000 characters.';
$string['event_question_asked'] = 'Question sent to the assistant';

$string['settings_pgheading'] = 'PostgreSQL connection';
$string['settings_pgheading_desc'] = 'RAG database where conversations are stored. Separate from Moodle\'s own database (MariaDB).';
$string['settings_persist'] = 'Store conversations';
$string['settings_persist_desc'] = 'When disabled, the assistant still answers but records nothing in PostgreSQL.';
$string['settings_pghost'] = 'Host';
$string['settings_pgport'] = 'Port';
$string['settings_pgdbname'] = 'Database';
$string['settings_pguser'] = 'User';
$string['settings_pgpass'] = 'Password';
$string['settings_pgpass_desc'] = 'Matches ASSISTANT_PASS in the server credentials file.';
$string['settings_cryptoheading'] = 'Cryptographic keys';
$string['settings_cryptoheading_desc'] = 'Changing these makes already stored data undecryptable. Back them up first.';
$string['settings_hmacsalt'] = 'HMAC-SHA256 salt';
$string['settings_hmacsalt_desc'] = 'One-way anonymisation of the user identifier. Matches HMAC_SALT.';
$string['settings_cryptokey'] = 'AES-256 encryption key';
$string['settings_cryptokey_desc'] = 'Two-way encryption of message contents. Matches CRYPTO_KEY.';

// --- RAG and local AI ---
$string['settings_ragheading'] = 'Retrieval-augmented generation (RAG) and local AI';
$string['settings_ragheading_desc'] = 'When disabled, the assistant answers from the fixed role-based FAQ. When enabled it searches the indexed course material and drafts the answer with the local model. On any failure it falls back to the FAQ: a poor answer beats a broken chat.';
$string['settings_ragenabled'] = 'Enable RAG';
$string['settings_ragenabled_desc'] = 'Requires the course to be indexed with the server-side indexer.';
$string['settings_ollamaurl'] = 'Ollama URL';
$string['settings_ollamaurl_desc'] = 'Without the /v1 suffix. For private IPs you may need to adjust curlsecurityblockedhosts in the site settings.';
$string['settings_embedmodel'] = 'Embedding model';
$string['settings_embedmodel_desc'] = 'Must be the SAME model used for indexing. Indexing with one and querying with another yields meaningless results.';
$string['settings_embeddim'] = 'Embedding dimensions';
$string['settings_embeddim_desc'] = 'Must match the vector(N) column in the schema. BGE-M3 produces 1024.';
$string['settings_chatmodel'] = 'Generation model';
$string['settings_chatmodel_desc'] = 'Drafts the answer from the retrieved material.';
$string['settings_ragk'] = 'Chunks to retrieve';
$string['settings_ragk_desc'] = 'Below 3 loses context when the answer is split; above 8 adds noise.';
$string['settings_ragumbral'] = 'Distance threshold';
$string['settings_ragumbral_desc'] = 'Maximum cosine distance accepted, 0 to 2. Lower is stricter.';
$string['settings_ragtemp'] = 'Temperature';
$string['settings_ragtemp_desc'] = 'Keep it low (0.1 to 0.3) so it sticks to the material.';
$string['settings_ragmaxtokens'] = 'Maximum answer tokens';
$string['settings_ragmaxtokens_desc'] = 'Length limit for the generated answer.';
$string['settings_embedtimeout'] = 'Embedding timeout (s)';
$string['settings_embedtimeout_desc'] = 'The first request can take ~17 s while Ollama loads the model.';
$string['settings_chattimeout'] = 'Generation timeout (s)';
$string['settings_chattimeout_desc'] = 'Cold-starting the chat model adds about 6 s.';
$string['settings_ragprompt'] = 'Prompt template';
$string['settings_ragprompt_desc'] = 'Leave empty for the default. Placeholders: {curso}, {contexto}, {pregunta}.';
$string['rag_nocontext'] = 'I do not have that information in the course material.';
$string['rag_sources'] = 'Sources';
$string['ragollamaerror'] = 'Error contacting the model: {$a}';
$string['ragdimmismatch'] = 'The model returned {$a->got} dimensions but the schema expects {$a->expected}.';
$string['settings_ragnumctx'] = 'Context window (num_ctx)';
$string['settings_ragnumctx_desc'] = 'Sent to Ollama and overrides the Modelfile. Too small and Ollama silently truncates the prompt, losing the beginning first. With 5 chunks you need at least 8192.';
$string['settings_ragmarcadores'] = 'Phrases meaning "I do not know"';
$string['settings_ragmarcadores_desc'] = 'One per line. If the answer contains one, it is recorded as unanswered. Adjust when using a model with its own SYSTEM prompt. Compared case- and accent-insensitively. Leave empty for the defaults.';

// Answer rating (rag_dialogue.message_feedback).
$string['rag_feedback_q'] = 'Was this helpful?';
$string['rag_feedback_yes'] = 'Yes, it helped';
$string['rag_feedback_no'] = 'It did not help';
$string['rag_feedback_thanks'] = 'Thanks for the feedback.';
$string['rag_feedback_fail'] = 'Your rating could not be saved.';

// FastAPI orchestrator.
$string['settings_orqheading'] = 'Operating mode';
$string['settings_orqheading_desc'] = 'Choose what searches the course material and calls the model. It can be changed at any time.';
$string['settings_modo'] = 'Mode';
$string['settings_modo_desc'] = 'With the orchestrator, content controls are applied and per-stage times are stored. In that mode conversations are always stored and the RAG settings below are not used.';
$string['settings_modo_directo'] = 'Direct (the plugin does everything)';
$string['settings_modo_orquestador'] = 'FastAPI orchestrator';
$string['settings_orqurl'] = 'Orchestrator URL';
$string['settings_orqurl_desc'] = 'Without /v1. For example http://orquestador:8000.';
$string['settings_orqclave'] = 'Token signing key';
$string['settings_orqclave_desc'] = 'At least 32 characters. Must match ORQ_TOKEN_CLAVE in the orchestrator.';
$string['settings_orqtimeout'] = 'Orchestrator timeout (s)';
$string['settings_orqtimeout_desc'] = 'Longest wait for an answer before using the fixed answers.';
$string['orq_nodisponible'] = 'The assistant is not available right now. Please try again in a few minutes.';
$string['helizllama:index'] = 'Update the material used by the assistant';
$string['task_indexar'] = 'Update the material of a course in HelizLlama';
$string['task_conciliar'] = 'Daily review of HelizLlama material';
