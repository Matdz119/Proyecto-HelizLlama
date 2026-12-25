-- ---------------------------------------------------------------------------
-- Faltaban 'label' y 'book' en el CHECK de rag_chronology.course_activities.
--
-- El indexador lee etiquetas (MODULOS_SOPORTADOS en moodle_ro.py las incluye)
-- y las inserta en la cronologia, pero el CHECK vivo de la base solo admitia
-- assign, resource, page, forum, wiki, quiz, url, folder. El curso 39
-- (Aseguramiento) tiene 10 etiquetas, asi que el indexado moria con:
--
--   psycopg2.errors.CheckViolation: new row for relation "course_activities"
--   violates check constraint "course_activities_module_type_check"
--
-- Y moria DESPUES de leer las 36 actividades, en sincronizar_cronologia(),
-- antes de crear la version en sombra: por eso el curso quedaba con 0
-- fragmentos y el asistente contestaba "no tengo esa informacion".
--
-- Las listas de abajo son las de 02_migracion.sql, que contemplaba el caso
-- pero nunca se aplico a esta base (su columna activity_attachments.module_type
-- tampoco existe). Esto aplica solo la parte de los CHECK: lo demas de esa
-- migracion se queda como esta, que es como el sistema lleva funcionando.
--
-- Las tablas son de 'postgres', asi que esto necesita sudo:
--
--   sudo -u postgres psql -d helizllama -f 03_fix_module_type_check.sql
--
-- (confirma el nombre de la base; en config.py es pg_db)
-- ---------------------------------------------------------------------------

BEGIN;

ALTER TABLE rag_chronology.course_activities
    DROP CONSTRAINT IF EXISTS course_activities_module_type_check;
ALTER TABLE rag_chronology.course_activities
    ADD CONSTRAINT course_activities_module_type_check
    CHECK (module_type IN ('assign', 'resource', 'page', 'forum', 'wiki',
                           'quiz', 'url', 'folder', 'label', 'book'));

-- course_documents ya admitia 'label' pero no 'book'. Se igualan las dos
-- listas para que no vuelva a pasar lo mismo por el otro lado.
ALTER TABLE rag_knowledge.course_documents
    DROP CONSTRAINT IF EXISTS course_documents_module_type_check;
ALTER TABLE rag_knowledge.course_documents
    ADD CONSTRAINT course_documents_module_type_check
    CHECK (module_type IN ('assign', 'resource', 'page', 'forum', 'wiki',
                           'quiz', 'url', 'folder', 'label', 'book'));

COMMIT;

-- Comprobacion
SELECT conrelid::regclass::text AS tabla, pg_get_constraintdef(oid) AS def
  FROM pg_constraint
 WHERE conname IN ('course_activities_module_type_check',
                   'course_documents_module_type_check');
