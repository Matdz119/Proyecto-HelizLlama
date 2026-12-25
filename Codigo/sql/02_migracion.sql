-- ===========================================================================
--  HelizLlama - migracion de esquema v3 -> v4
--
--  Corrige los problemas de integridad referencial detectados en la revision:
--    1. rag_chronology era una isla sin ninguna FK hacia el resto.
--    2. moodle_course_id estaba duplicado sin nada que garantizara que
--       coincidiera con el padre, y es la columna que usan las politicas RLS.
--    3. message_chunks perdia las citas al purgar versiones antiguas del
--       indice, destruyendo la trazabilidad de las respuestas.
--    4. index_versions y course_documents no tenian RLS pese a llevar
--       moodle_course_id y ser consultadas directamente por el asistente.
--
--  Se ejecuta como `postgres` porque las 13 tablas son propiedad de ese rol.
--  Todo va en una sola transaccion: si algo falla, no queda nada a medias.
--
--  REQUISITO: haber corrido antes 01_backup.sh
-- ===========================================================================

\set ON_ERROR_STOP on
\timing on

BEGIN;

-- ---------------------------------------------------------------------------
-- 0. Comprobaciones previas. Si los datos actuales no cumplen las nuevas
--    restricciones, se aborta aqui en lugar de fallar a medio camino.
-- ---------------------------------------------------------------------------
DO $comprobar$
DECLARE
    n bigint;
BEGIN
    -- Documentos cuya actividad no existe en la cronologia.
    SELECT count(*) INTO n
      FROM rag_knowledge.course_documents d
     WHERE NOT EXISTS (
        SELECT 1 FROM rag_chronology.course_activities a
         WHERE a.moodle_course_id = d.moodle_course_id
           AND a.moodle_cmid      = d.moodle_cmid);
    IF n > 0 THEN
        RAISE EXCEPTION
            'Hay % documento(s) sin actividad en la cronologia. Reindexa antes de migrar.', n;
    END IF;

    -- Deriva del discriminador de curso entre documento y su version.
    SELECT count(*) INTO n
      FROM rag_knowledge.course_documents d
      JOIN rag_knowledge.index_versions v USING (version_id)
     WHERE d.moodle_course_id <> v.moodle_course_id;
    IF n > 0 THEN
        RAISE EXCEPTION
            'Hay % documento(s) cuyo moodle_course_id no coincide con su version.', n;
    END IF;

    -- Deriva del discriminador entre fragmento y su documento.
    SELECT count(*) INTO n
      FROM rag_knowledge.document_chunks ch
      JOIN rag_knowledge.course_documents d USING (document_id)
     WHERE ch.moodle_course_id <> d.moodle_course_id;
    IF n > 0 THEN
        RAISE EXCEPTION
            'Hay % fragmento(s) cuyo moodle_course_id no coincide con su documento.', n;
    END IF;

    RAISE NOTICE 'Comprobaciones previas: sin inconsistencias.';
END
$comprobar$;


-- ---------------------------------------------------------------------------
-- 0b. Alinear las listas de tipos de modulo de las dos tablas.
--
--     Estaban descoordinadas y la FK del paso 1 convierte esa descoordinacion
--     en un fallo duro del indexado:
--
--       course_activities admitia:  assign resource page forum wiki quiz url folder
--       course_documents admitia:   assign resource page forum wiki      url folder label
--
--     O sea que 'label' se podia indexar como documento pero NO existir en la
--     cronologia, y 'book' -que el indexador si sabe leer, capitulo por
--     capitulo- no estaba admitido en ninguna de las dos. Hoy no ha estallado
--     solo porque los dos cursos sembrados no tienen etiquetas ni libros; en
--     cuanto alguien anada una, el indexado se cae con una violacion de CHECK.
--
--     Se dejan las dos listas identicas, con la union de todo lo que el
--     indexador sabe tratar. Cual de esos tipos acaba realmente en el indice
--     lo decide `tipos_ok` en indexador.py, que es donde debe decidirse: el
--     CHECK esta para impedir basura, no para hacer de filtro de negocio.
-- ---------------------------------------------------------------------------
ALTER TABLE rag_chronology.course_activities
    DROP CONSTRAINT IF EXISTS course_activities_module_type_check;
ALTER TABLE rag_chronology.course_activities
    ADD CONSTRAINT course_activities_module_type_check
    CHECK (module_type IN ('assign', 'resource', 'page', 'forum', 'wiki',
                           'quiz', 'url', 'folder', 'label', 'book'));

ALTER TABLE rag_knowledge.course_documents
    DROP CONSTRAINT IF EXISTS course_documents_module_type_check;
ALTER TABLE rag_knowledge.course_documents
    ADD CONSTRAINT course_documents_module_type_check
    CHECK (module_type IN ('assign', 'resource', 'page', 'forum', 'wiki',
                           'quiz', 'url', 'folder', 'label', 'book'));


-- ---------------------------------------------------------------------------
-- 1. Conectar la isla de cronologia con el resto del esquema.
--
--    Se puede hacer porque el indexador llama a sincronizar_cronologia()
--    ANTES de insertar en course_documents, y los documentos con texto son
--    siempre un subconjunto de las actividades leidas. La direccion es la
--    correcta: la cronologia es el catalogo completo de actividades y el
--    conocimiento es la parte de ese catalogo que tiene texto indexable.
--
--    ON DELETE RESTRICT y no CASCADE: la cronologia debe sobrevivir a los
--    reindexados. Si alguna vez se borra una actividad de la cronologia
--    teniendo documentos vivos, queremos que falle y se vea, no que se lleve
--    el indice por delante en silencio.
-- ---------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS ix_course_documents_actividad
    ON rag_knowledge.course_documents (moodle_course_id, moodle_cmid);

ALTER TABLE rag_knowledge.course_documents
    DROP CONSTRAINT IF EXISTS course_documents_actividad_fkey;

ALTER TABLE rag_knowledge.course_documents
    ADD CONSTRAINT course_documents_actividad_fkey
    FOREIGN KEY (moodle_course_id, moodle_cmid)
    REFERENCES rag_chronology.course_activities (moodle_course_id, moodle_cmid)
    ON UPDATE CASCADE
    ON DELETE RESTRICT;


-- ---------------------------------------------------------------------------
-- 2. Blindar el discriminador de curso con claves ajenas compuestas.
--
--    moodle_course_id esta repetido en course_documents y document_chunks a
--    proposito: las politicas RLS lo necesitan en la propia fila para no
--    tener que hacer un JOIN en cada comprobacion. El problema es que nada
--    impedia que esa copia discrepara del padre, y una fila con el curso
--    equivocado queda visible desde un curso ajeno. Con la FK compuesta la
--    copia ya no puede mentir: el aislamiento pasa a ser seguro por
--    construccion y no por confianza en el codigo que inserta.
-- ---------------------------------------------------------------------------

-- Lado referenciado: version_id ya es PK, asi que este UNIQUE solo existe
-- para que la FK compuesta tenga a que apuntar.
ALTER TABLE rag_knowledge.index_versions
    DROP CONSTRAINT IF EXISTS index_versions_id_curso_key;
ALTER TABLE rag_knowledge.index_versions
    ADD CONSTRAINT index_versions_id_curso_key UNIQUE (version_id, moodle_course_id);

ALTER TABLE rag_knowledge.course_documents
    DROP CONSTRAINT IF EXISTS course_documents_id_curso_key;
ALTER TABLE rag_knowledge.course_documents
    ADD CONSTRAINT course_documents_id_curso_key UNIQUE (document_id, moodle_course_id);

-- course_documents -> index_versions, ahora llevando el curso dentro.
ALTER TABLE rag_knowledge.course_documents
    DROP CONSTRAINT IF EXISTS course_documents_version_id_fkey;
ALTER TABLE rag_knowledge.course_documents
    DROP CONSTRAINT IF EXISTS course_documents_version_fkey;
ALTER TABLE rag_knowledge.course_documents
    ADD CONSTRAINT course_documents_version_fkey
    FOREIGN KEY (version_id, moodle_course_id)
    REFERENCES rag_knowledge.index_versions (version_id, moodle_course_id)
    ON DELETE CASCADE;

-- document_chunks -> course_documents, idem.
ALTER TABLE rag_knowledge.document_chunks
    DROP CONSTRAINT IF EXISTS document_chunks_document_id_fkey;
ALTER TABLE rag_knowledge.document_chunks
    DROP CONSTRAINT IF EXISTS document_chunks_document_fkey;
ALTER TABLE rag_knowledge.document_chunks
    ADD CONSTRAINT document_chunks_document_fkey
    FOREIGN KEY (document_id, moodle_course_id)
    REFERENCES rag_knowledge.course_documents (document_id, moodle_course_id)
    ON DELETE CASCADE;


-- ---------------------------------------------------------------------------
-- 3. Que las citas sobrevivan a la purga del indice.
--
--    Antes: message_chunks.chunk_id -> document_chunks ON DELETE CASCADE, y
--    chunk_id formaba parte de la PK. Como purgar_versiones_viejas() borra
--    las versiones archivadas, la cascada llegaba hasta aqui y borraba las
--    citas de respuestas ya dadas: al tercer reindexado, las respuestas
--    antiguas se quedaban sin procedencia. La trazabilidad del RAG es
--    justamente lo que hay que poder demostrar, asi que no puede depender de
--    que el fragmento siga existiendo.
--
--    Ahora: la cita guarda una copia del titulo, la URL y el tipo, la PK pasa
--    a (message_id, rank_position) -que es la clave natural: cada mensaje
--    tiene sus citas ordenadas- y chunk_id queda anulable con SET NULL. Asi
--    la cita sigue siendo legible y enlazable aunque el fragmento ya no este,
--    igual que assistant_telemetry.version_id ya hacia con SET NULL.
-- ---------------------------------------------------------------------------
ALTER TABLE rag_dialogue.message_chunks
    ADD COLUMN IF NOT EXISTS moodle_course_id integer,
    ADD COLUMN IF NOT EXISTS moodle_cmid      integer,
    ADD COLUMN IF NOT EXISTS module_type      varchar(16),
    ADD COLUMN IF NOT EXISTS document_title   varchar(255),
    ADD COLUMN IF NOT EXISTS source_url       varchar(512);

-- El orden de estos tres pasos no es intercambiable. Una columna que forma
-- parte de una clave primaria es NOT NULL por definicion, y PostgreSQL
-- rechaza el DROP NOT NULL mientras siga en la PK:
--   ERROR: column "chunk_id" is in a primary key
-- Asi que primero se suelta la PK vieja, luego se permite el NULL, y la PK
-- nueva se crea despues sobre (message_id, rank_position).
ALTER TABLE rag_dialogue.message_chunks
    DROP CONSTRAINT IF EXISTS message_chunks_pkey;

ALTER TABLE rag_dialogue.message_chunks
    ALTER COLUMN chunk_id DROP NOT NULL;

ALTER TABLE rag_dialogue.message_chunks
    ADD CONSTRAINT message_chunks_pkey PRIMARY KEY (message_id, rank_position);

ALTER TABLE rag_dialogue.message_chunks
    DROP CONSTRAINT IF EXISTS message_chunks_chunk_id_fkey;
ALTER TABLE rag_dialogue.message_chunks
    DROP CONSTRAINT IF EXISTS message_chunks_chunk_fkey;
ALTER TABLE rag_dialogue.message_chunks
    ADD CONSTRAINT message_chunks_chunk_fkey
    FOREIGN KEY (chunk_id)
    REFERENCES rag_knowledge.document_chunks (chunk_id)
    ON DELETE SET NULL;

ALTER TABLE rag_dialogue.message_chunks
    ALTER COLUMN moodle_course_id SET NOT NULL,
    ALTER COLUMN moodle_cmid      SET NOT NULL,
    ALTER COLUMN module_type      SET NOT NULL,
    ALTER COLUMN document_title   SET NOT NULL,
    ALTER COLUMN source_url       SET NOT NULL;

-- Indice del lado que referencia: sin el, cada DELETE en document_chunks
-- obliga a un recorrido secuencial de message_chunks para aplicar SET NULL.
CREATE INDEX IF NOT EXISTS ix_message_chunks_chunk
    ON rag_dialogue.message_chunks (chunk_id);

COMMENT ON COLUMN rag_dialogue.message_chunks.chunk_id IS
    'Fragmento que sustento la respuesta. Queda NULL si la version del indice se purgo; la cita sigue siendo legible por las columnas copiadas.';


-- ---------------------------------------------------------------------------
-- 4. v_most_cited_documents dejaba de contar las citas purgadas.
--
--    La vista unia message_chunks -> document_chunks -> course_documents, asi
--    que en cuanto se purgaba una version perdia esas filas y el ranking
--    quedaba sesgado hacia lo recien indexado. Ahora lee las columnas
--    copiadas de la propia cita, que no se van nunca.
--
--    Cambia la lista de columnas (desaparece document_id, aparece
--    last_cited_at), asi que hay que recrearla y no basta CREATE OR REPLACE.
-- ---------------------------------------------------------------------------
DROP VIEW IF EXISTS rag_dialogue.v_most_cited_documents;
CREATE VIEW rag_dialogue.v_most_cited_documents
    WITH (security_invoker = true) AS
SELECT mc.moodle_course_id,
       mc.moodle_cmid,
       mc.module_type,
       mc.document_title,
       mc.source_url,
       count(*)                                    AS times_cited,
       round(avg(mc.similarity_score)::numeric, 4) AS avg_similarity_score,
       max(m.created_at)                           AS last_cited_at
  FROM rag_dialogue.message_chunks mc
  JOIN rag_dialogue.messages m USING (message_id)
 GROUP BY mc.moodle_course_id, mc.moodle_cmid, mc.module_type,
          mc.document_title, mc.source_url
 ORDER BY count(*) DESC;

-- La vista se recrea desde cero, asi que hay que devolver los permisos.
GRANT SELECT                         ON rag_dialogue.v_most_cited_documents TO auditor_ro;
GRANT SELECT, INSERT, UPDATE         ON rag_dialogue.v_most_cited_documents TO heliz_assistant_svc;


-- ---------------------------------------------------------------------------
-- 5. RLS en las tablas que llevaban moodle_course_id y no la tenian.
--
--    El asistente consulta course_documents e index_versions directamente
--    (documentos_indexados, estado_indice). Sin RLS, un WHERE mal escrito en
--    cualquiera de esas consultas cruza cursos sin que nada lo frene. Se usa
--    exactamente la misma expresion que las tres politicas ya existentes,
--    para no introducir un segundo criterio distinto.
-- ---------------------------------------------------------------------------
ALTER TABLE rag_knowledge.course_documents ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rls_documents_course_isolation ON rag_knowledge.course_documents;
CREATE POLICY rls_documents_course_isolation ON rag_knowledge.course_documents
    FOR ALL
    USING (current_setting('app.current_course_id', true) IS NULL
           OR moodle_course_id = current_setting('app.current_course_id', true)::integer)
    WITH CHECK (current_setting('app.current_course_id', true) IS NULL
           OR moodle_course_id = current_setting('app.current_course_id', true)::integer);

ALTER TABLE rag_knowledge.index_versions ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rls_versions_course_isolation ON rag_knowledge.index_versions;
CREATE POLICY rls_versions_course_isolation ON rag_knowledge.index_versions
    FOR ALL
    USING (current_setting('app.current_course_id', true) IS NULL
           OR moodle_course_id = current_setting('app.current_course_id', true)::integer)
    WITH CHECK (current_setting('app.current_course_id', true) IS NULL
           OR moodle_course_id = current_setting('app.current_course_id', true)::integer);

-- Y en las citas, que ahora tambien llevan el curso.
ALTER TABLE rag_dialogue.message_chunks ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS rls_message_chunks_course_isolation ON rag_dialogue.message_chunks;
CREATE POLICY rls_message_chunks_course_isolation ON rag_dialogue.message_chunks
    FOR ALL
    USING (current_setting('app.current_course_id', true) IS NULL
           OR moodle_course_id = current_setting('app.current_course_id', true)::integer)
    WITH CHECK (current_setting('app.current_course_id', true) IS NULL
           OR moodle_course_id = current_setting('app.current_course_id', true)::integer);


-- ---------------------------------------------------------------------------
-- 6. indexing_jobs: faltaba el indice para buscar trabajo pendiente, que es
--    justo la unica consulta que esa tabla va a recibir.
--
--    Los estados validos son pending/processing/completed/failed, no
--    pending/running: el CHECK de la tabla no admite 'running'.
-- ---------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS ix_indexing_jobs_pendientes
    ON rag_knowledge.indexing_jobs (job_status, queued_at)
    WHERE job_status IN ('pending', 'processing');

-- Y el mismo problema de trazabilidad que message_chunks: version_id apuntaba
-- con ON DELETE CASCADE, asi que purgar una version borraba el registro del
-- intento que la habia construido. El historial de indexados tiene que durar
-- mas que el indice que produjo.
ALTER TABLE rag_knowledge.indexing_jobs
    DROP CONSTRAINT IF EXISTS indexing_jobs_version_id_fkey;
ALTER TABLE rag_knowledge.indexing_jobs
    ADD CONSTRAINT indexing_jobs_version_id_fkey
    FOREIGN KEY (version_id)
    REFERENCES rag_knowledge.index_versions (version_id)
    ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS ix_indexing_jobs_version
    ON rag_knowledge.indexing_jobs (version_id);


-- ---------------------------------------------------------------------------
-- 7. Retirar activity_submission_stats.
--
--    Esa tabla solo se puede llenar con datos que el lector de Moodle no
--    tiene permiso para ver, y no por descuido: enrolled_students_count sale
--    de user_enrolments y role_assignments, y submitted_count de
--    assign_submission. Las tres se excluyeron a proposito del GRANT del rol
--    heliz_reader, porque el asistente no debe poder ver quien esta
--    matriculado ni quien ha entregado.
--
--    Llenarla exigiria ampliar esos permisos y echar abajo esa garantia. Se
--    retira la tabla, que es lo coherente: el esquema deja de prometer una
--    metrica que el diseno de privacidad no permite calcular. Mejor una tabla
--    que no existe que una tabla vacia que hay que justificar.
--
--    Si algun dia hiciera falta, el sitio correcto seria un proceso aparte
--    con sus propias credenciales y su propio consentimiento, no el lector
--    del indexador.
-- ---------------------------------------------------------------------------

-- La vista la usa, asi que primero hay que recrearla sin esas columnas.
DROP VIEW IF EXISTS rag_chronology.v_course_chronology;

DROP TABLE IF EXISTS rag_chronology.activity_submission_stats;

CREATE VIEW rag_chronology.v_course_chronology
    WITH (security_invoker = true) AS
SELECT a.activity_id,
       a.moodle_course_id,
       a.moodle_cmid,
       a.module_type,
       a.activity_title,
       a.section_name,
       a.source_url,
       a.created_in_moodle_at  AS activity_uploaded_at,
       a.modified_in_moodle_at AS activity_modified_at,
       s.open_date,
       s.due_date,
       s.cutoff_date,
       CASE
           WHEN s.cutoff_date IS NOT NULL AND now() > s.cutoff_date THEN 'closed'
           WHEN s.due_date    IS NOT NULL AND now() > s.due_date    THEN 'overdue'
           WHEN s.open_date   IS NOT NULL AND now() < s.open_date   THEN 'scheduled'
           ELSE 'open'
       END                     AS temporal_status,
       count(att.attachment_id) AS attached_files_count,
       max(att.uploaded_at)     AS latest_file_uploaded_at,
       a.synced_at
  FROM rag_chronology.course_activities a
  LEFT JOIN rag_chronology.activity_schedules   s   USING (activity_id)
  LEFT JOIN rag_chronology.activity_attachments att USING (activity_id)
 GROUP BY a.activity_id, a.moodle_course_id, a.moodle_cmid, a.module_type,
          a.activity_title, a.section_name, a.source_url,
          a.created_in_moodle_at, a.modified_in_moodle_at,
          s.open_date, s.due_date, s.cutoff_date, a.synced_at
 ORDER BY COALESCE(s.due_date, a.created_in_moodle_at) DESC;

GRANT SELECT ON rag_chronology.v_course_chronology TO auditor_ro;
GRANT SELECT ON rag_chronology.v_course_chronology TO heliz_assistant_svc;
GRANT SELECT ON rag_chronology.v_course_chronology TO heliz_ingestor_svc;


-- ---------------------------------------------------------------------------
-- 8. Las vistas saltaban RLS.
--
--    Una vista normal se ejecuta con los privilegios de SU DUENO, y las cuatro
--    son de `postgres`, que es superusuario y por tanto ignora RLS. Resultado:
--    el aislamiento por curso se podia esquivar sin mas que consultar la vista
--    en lugar de la tabla. No es teorico: heliz_assistant_svc tiene SELECT
--    sobre todas ellas.
--
--    security_invoker = true (PostgreSQL 15+) hace que la vista se ejecute con
--    los privilegios de quien consulta, asi que las politicas RLS se aplican
--    igual que si leyera la tabla directamente. No rompe a nadie: auditor_ro
--    tiene SELECT sobre todas las tablas de base de estas vistas, y al no
--    fijar app.current_course_id entra por la rama permisiva y sigue viendo
--    todo, como hasta ahora.
--
--    v_unanswered_questions se queda SIN security_invoker a proposito, y
--    conviene saber por que: llama a rag_security.try_decrypt(), y auditor_ro
--    no tiene EXECUTE sobre esa funcion. Ejecutandose como su dueno, la vista
--    es el unico punto por el que el auditor ve preguntas descifradas, sin
--    poseer el privilegio de descifrar nada mas. Es una desclasificacion
--    controlada y deliberada; cambiarla dejaria al auditor sin esa vista.
-- ---------------------------------------------------------------------------
ALTER VIEW rag_dialogue.v_course_usage SET (security_invoker = true);

COMMENT ON VIEW rag_dialogue.v_unanswered_questions IS
    'Sin security_invoker a proposito: corre como su dueno para que auditor_ro pueda leer las preguntas descifradas sin tener EXECUTE sobre rag_security.try_decrypt. Punto de desclasificacion controlada.';


COMMIT;

-- ---------------------------------------------------------------------------
-- Verificacion
-- ---------------------------------------------------------------------------
\echo
\echo '=== claves ajenas despues de migrar ==='
SELECT con.conname,
       n.nspname || '.' || c.relname AS origen,
       pg_get_constraintdef(con.oid)  AS definicion
  FROM pg_constraint con
  JOIN pg_class c      ON c.oid = con.conrelid
  JOIN pg_namespace n  ON n.oid = c.relnamespace
 WHERE con.contype = 'f' AND n.nspname LIKE 'rag%'
 ORDER BY 2, 1;

\echo
\echo '=== RLS por tabla ==='
SELECT n.nspname || '.' || c.relname AS tabla, c.relrowsecurity AS rls
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE c.relkind = 'r' AND n.nspname LIKE 'rag%'
 ORDER BY 1;

\echo
\echo '=== vistas: security_invoker (v_unanswered_questions sin el, a proposito) ==='
SELECT n.nspname || '.' || c.relname AS vista,
       COALESCE(array_to_string(c.reloptions, ', '), '(como su dueno)') AS opciones
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE c.relkind = 'v' AND n.nspname LIKE 'rag%'
 ORDER BY 1;

\echo
\echo '=== columnas de message_chunks (deben ser 9) ==='
SELECT count(*) AS columnas
  FROM information_schema.columns
 WHERE table_schema = 'rag_dialogue' AND table_name = 'message_chunks';
