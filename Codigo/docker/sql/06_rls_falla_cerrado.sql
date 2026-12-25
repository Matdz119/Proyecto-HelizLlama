-- Aislamiento por curso que falla cerrado.
-- Antes, si app.current_course_id no estaba fijado, se devolvian las filas de
-- todos los cursos. Ahora no se devuelve ni se acepta ninguna.
\set ON_ERROR_STOP on
BEGIN;
ALTER POLICY rls_documents_course_isolation ON rag_knowledge.course_documents
    USING (moodle_course_id = NULLIF(current_setting('app.current_course_id', true), '')::integer)
    WITH CHECK (moodle_course_id = NULLIF(current_setting('app.current_course_id', true), '')::integer);
ALTER POLICY rls_chunks_course_isolation ON rag_knowledge.document_chunks
    USING (moodle_course_id = NULLIF(current_setting('app.current_course_id', true), '')::integer)
    WITH CHECK (moodle_course_id = NULLIF(current_setting('app.current_course_id', true), '')::integer);
ALTER POLICY rls_versions_course_isolation ON rag_knowledge.index_versions
    USING (moodle_course_id = NULLIF(current_setting('app.current_course_id', true), '')::integer)
    WITH CHECK (moodle_course_id = NULLIF(current_setting('app.current_course_id', true), '')::integer);
ALTER POLICY rls_activities_course_isolation ON rag_chronology.course_activities
    USING (moodle_course_id = NULLIF(current_setting('app.current_course_id', true), '')::integer)
    WITH CHECK (moodle_course_id = NULLIF(current_setting('app.current_course_id', true), '')::integer);
ALTER POLICY rls_conversations_course_isolation ON rag_dialogue.conversations
    USING (moodle_course_id = NULLIF(current_setting('app.current_course_id', true), '')::integer)
    WITH CHECK (moodle_course_id = NULLIF(current_setting('app.current_course_id', true), '')::integer);
ALTER POLICY rls_message_chunks_course_isolation ON rag_dialogue.message_chunks
    USING (moodle_course_id = NULLIF(current_setting('app.current_course_id', true), '')::integer)
    WITH CHECK (moodle_course_id = NULLIF(current_setting('app.current_course_id', true), '')::integer);
COMMIT;
