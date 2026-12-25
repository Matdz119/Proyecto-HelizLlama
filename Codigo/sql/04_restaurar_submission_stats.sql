-- ===========================================================================
--  HelizLlama - correccion: restaurar activity_submission_stats
--
--  QUE PASO
--  --------
--  La migracion 02 retiro rag_chronology.activity_submission_stats. La
--  decision se tomo en noviembre, y entonces era correcta: la tabla exigia
--  datos (matriculas y entregas) que el rol lector de Moodle no tenia
--  permiso para ver, y ampliar ese permiso habria debilitado la garantia de
--  minimo privilegio.
--
--  Pero entre noviembre y hoy esa limitacion se resolvio bien: se ampliaron
--  los GRANT de forma acotada (05_grants_entregas.sql) y se implemento
--  moodle_ro.estadisticas_entrega(), que devuelve SOLO agregados -ningun id
--  ni nombre de alumno- y escribe en una tabla que ademas no tiene columna
--  donde cupieran. La privacidad queda garantizada por la forma del esquema,
--  no por renunciar al dato.
--
--  El error fue mio: valide "nadie usa esta tabla" contra el codigo de
--  noviembre y aplique la migracion hoy, contra un codigo que ya habia
--  cambiado. Resultado: el indexador se cae con
--      UndefinedTable: relation "rag_chronology.activity_submission_stats"
--      does not exist
--
--  QUE HACE ESTO
--  -------------
--  Recrea la tabla con su definicion original, le devuelve los permisos que
--  tenian sus tablas hermanas, y restaura las columnas de entregas en
--  v_course_chronology. No se pierde informacion: estas cifras se recalculan
--  enteras en cada indexado, asi que el primer reindexado las repuebla.
--
--  Se ejecuta como `postgres`, igual que las anteriores.
-- ===========================================================================

\set ON_ERROR_STOP on
\timing on

BEGIN;

-- ---------------------------------------------------------------------------
-- 1. La tabla, con la definicion exacta que tenia en schema_v3.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS rag_chronology.activity_submission_stats (
    activity_id             INTEGER     PRIMARY KEY
                            REFERENCES rag_chronology.course_activities (activity_id)
                            ON DELETE CASCADE,
    enrolled_students_count SMALLINT    NOT NULL DEFAULT 0
                            CHECK (enrolled_students_count >= 0),
    submitted_count         SMALLINT    NOT NULL DEFAULT 0
                            CHECK (submitted_count >= 0),
    draft_count             SMALLINT    NOT NULL DEFAULT 0
                            CHECK (draft_count >= 0),
    last_submission_at      TIMESTAMPTZ,
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT now()
);

COMMENT ON TABLE rag_chronology.activity_submission_stats IS
    'Solo agregados por actividad. No hay ninguna columna que pueda contener la identidad de un estudiante, y es deliberado: el esquema impide la fuga, no solo el codigo que inserta.';

-- Mismos permisos que sus tablas hermanas de rag_chronology: el ingestor
-- escribe, el asistente y el auditor solo leen.
GRANT SELECT, INSERT, UPDATE, DELETE ON rag_chronology.activity_submission_stats TO heliz_ingestor_svc;
GRANT SELECT                         ON rag_chronology.activity_submission_stats TO heliz_assistant_svc;
GRANT SELECT                         ON rag_chronology.activity_submission_stats TO auditor_ro;


-- ---------------------------------------------------------------------------
-- 2. La vista, con las columnas de entregas de vuelta.
--
--    Se conserva security_invoker = true, que lo anadio la migracion 02 para
--    que la vista no saltara las politicas RLS: eso sigue siendo correcto y
--    no tiene nada que ver con este arreglo.
-- ---------------------------------------------------------------------------
DROP VIEW IF EXISTS rag_chronology.v_course_chronology;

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
       END                      AS temporal_status,
       count(att.attachment_id) AS attached_files_count,
       max(att.uploaded_at)     AS latest_file_uploaded_at,
       COALESCE(st.submitted_count::integer, 0)         AS submitted_count,
       COALESCE(st.enrolled_students_count::integer, 0) AS enrolled_students_count,
       CASE
           WHEN COALESCE(st.enrolled_students_count::integer, 0) > 0
           THEN round(st.submitted_count::numeric
                      / st.enrolled_students_count::numeric * 100, 2)
           ELSE 0::numeric
       END                      AS submission_percentage,
       a.synced_at
  FROM rag_chronology.course_activities a
  LEFT JOIN rag_chronology.activity_schedules         s   USING (activity_id)
  LEFT JOIN rag_chronology.activity_attachments       att USING (activity_id)
  LEFT JOIN rag_chronology.activity_submission_stats  st  USING (activity_id)
 GROUP BY a.activity_id, a.moodle_course_id, a.moodle_cmid, a.module_type,
          a.activity_title, a.section_name, a.source_url,
          a.created_in_moodle_at, a.modified_in_moodle_at,
          s.open_date, s.due_date, s.cutoff_date,
          st.submitted_count, st.enrolled_students_count, a.synced_at
 ORDER BY COALESCE(s.due_date, a.created_in_moodle_at) DESC;

GRANT SELECT ON rag_chronology.v_course_chronology TO auditor_ro;
GRANT SELECT ON rag_chronology.v_course_chronology TO heliz_assistant_svc;
GRANT SELECT ON rag_chronology.v_course_chronology TO heliz_ingestor_svc;

COMMIT;

-- ---------------------------------------------------------------------------
-- Verificacion
-- ---------------------------------------------------------------------------
\echo
\echo '=== la tabla existe y con que permisos ==='
SELECT c.relname, array_to_string(c.relacl, E'\n') AS permisos
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE n.nspname = 'rag_chronology' AND c.relname = 'activity_submission_stats';

\echo
\echo '=== columnas de entregas de vuelta en la vista ==='
SELECT column_name
  FROM information_schema.columns
 WHERE table_schema = 'rag_chronology'
   AND table_name = 'v_course_chronology'
   AND column_name IN ('submitted_count', 'enrolled_students_count',
                       'submission_percentage')
 ORDER BY 1;

\echo
\echo '=== la vista conserva security_invoker ==='
SELECT c.relname, COALESCE(array_to_string(c.reloptions, ', '), '(no)') AS opciones
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE n.nspname = 'rag_chronology' AND c.relkind = 'v';
