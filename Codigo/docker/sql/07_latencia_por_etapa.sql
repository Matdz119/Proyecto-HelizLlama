-- Tiempos por etapa. NULL en las filas anteriores: entonces no se median.
-- Recuperacion = embedding_ms + search_ms.
\set ON_ERROR_STOP on
BEGIN;
ALTER TABLE rag_dialogue.assistant_telemetry
    ADD COLUMN IF NOT EXISTS embedding_ms integer CHECK (embedding_ms >= 0),
    ADD COLUMN IF NOT EXISTS search_ms    integer CHECK (search_ms >= 0),
    ADD COLUMN IF NOT EXISTS llm_ms       integer CHECK (llm_ms >= 0);
COMMIT;
