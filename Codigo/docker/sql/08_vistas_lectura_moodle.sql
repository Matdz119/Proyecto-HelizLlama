-- Vistas de solo lectura para el asistente (MariaDB).
-- heliz_reader pierde el acceso a las tablas de Moodle y solo ve estas vistas:
-- sin nombres, notas, asistencia ni identificadores de estudiantes.
-- Conservan el nombre de la tabla para que el indexador no cambie sus consultas.
CREATE DATABASE IF NOT EXISTS heliz_vistas CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE heliz_vistas;

CREATE OR REPLACE SQL SECURITY DEFINER VIEW mdl_course AS
  SELECT id, category, shortname, fullname, idnumber, summary, startdate, enddate, visible FROM moodle.mdl_course;
CREATE OR REPLACE SQL SECURITY DEFINER VIEW mdl_course_categories AS SELECT id, name FROM moodle.mdl_course_categories;
CREATE OR REPLACE SQL SECURITY DEFINER VIEW mdl_course_sections AS SELECT id, course, section, name FROM moodle.mdl_course_sections;
CREATE OR REPLACE SQL SECURITY DEFINER VIEW mdl_modules AS SELECT id, name FROM moodle.mdl_modules;
CREATE OR REPLACE SQL SECURITY DEFINER VIEW mdl_course_modules AS
  SELECT id, course, module, instance, section, added, visible, deletioninprogress FROM moodle.mdl_course_modules;
CREATE OR REPLACE SQL SECURITY DEFINER VIEW mdl_context AS
  SELECT id, contextlevel, instanceid FROM moodle.mdl_context WHERE contextlevel IN (50, 70);

-- Solo material publicado: nunca entregas ni adjuntos de foros.
CREATE OR REPLACE SQL SECURITY DEFINER VIEW mdl_files AS
  SELECT id, contextid, component, filearea, filename, contenthash, filesize, mimetype, timecreated, timemodified
    FROM moodle.mdl_files
   WHERE component LIKE 'mod\_%' AND filearea IN ('content', 'intro', 'introattachment', 'chapter');

CREATE OR REPLACE SQL SECURITY DEFINER VIEW mdl_page AS SELECT id, course, name, intro, content, timemodified FROM moodle.mdl_page;
CREATE OR REPLACE SQL SECURITY DEFINER VIEW mdl_resource AS SELECT id, course, name, intro, timemodified FROM moodle.mdl_resource;
CREATE OR REPLACE SQL SECURITY DEFINER VIEW mdl_folder AS SELECT id, course, name, intro, timemodified FROM moodle.mdl_folder;
CREATE OR REPLACE SQL SECURITY DEFINER VIEW mdl_url AS SELECT id, course, name, intro, externalurl, timemodified FROM moodle.mdl_url;
CREATE OR REPLACE SQL SECURITY DEFINER VIEW mdl_label AS SELECT id, course, name, intro, timemodified FROM moodle.mdl_label;
CREATE OR REPLACE SQL SECURITY DEFINER VIEW mdl_book AS SELECT id, course, name, intro, timemodified FROM moodle.mdl_book;
CREATE OR REPLACE SQL SECURITY DEFINER VIEW mdl_book_chapters AS
  SELECT id, bookid, pagenum, title, content, hidden, timemodified FROM moodle.mdl_book_chapters;
CREATE OR REPLACE SQL SECURITY DEFINER VIEW mdl_quiz AS SELECT id, course, name, intro, timeopen, timeclose, timemodified FROM moodle.mdl_quiz;
CREATE OR REPLACE SQL SECURITY DEFINER VIEW mdl_assign AS
  SELECT id, course, name, intro, duedate, allowsubmissionsfromdate, cutoffdate, gradingduedate, grade, timemodified FROM moodle.mdl_assign;
CREATE OR REPLACE SQL SECURITY DEFINER VIEW mdl_forum AS SELECT id, course, name, intro, timemodified FROM moodle.mdl_forum;
CREATE OR REPLACE SQL SECURITY DEFINER VIEW mdl_forum_discussions AS SELECT id, course, forum, name FROM moodle.mdl_forum_discussions;

-- Solo mensajes del docente o del administrador, sin su identificador.
CREATE OR REPLACE SQL SECURITY DEFINER VIEW mdl_forum_posts AS
  SELECT p.id, p.discussion, p.subject, p.message, p.created, p.modified
    FROM moodle.mdl_forum_posts p
    JOIN moodle.mdl_forum_discussions d ON d.id = p.discussion
   WHERE p.deleted = 0 AND p.privatereplyto = 0
     AND (FIND_IN_SET(p.userid, (SELECT value FROM moodle.mdl_config WHERE name = 'siteadmins'))
          OR EXISTS (SELECT 1 FROM moodle.mdl_role_assignments ra
                       JOIN moodle.mdl_context x ON x.id = ra.contextid AND x.contextlevel = 50
                       JOIN moodle.mdl_role r ON r.id = ra.roleid
                      WHERE x.instanceid = d.course AND ra.userid = p.userid
                        AND r.archetype IN ('editingteacher', 'teacher', 'manager')));

-- Cifras agregadas.
CREATE OR REPLACE SQL SECURITY DEFINER VIEW v_matricula AS
  SELECT e.courseid AS curso, r.shortname AS rol, COUNT(DISTINCT ue.userid) AS n
    FROM moodle.mdl_user_enrolments ue
    JOIN moodle.mdl_enrol e ON e.id = ue.enrolid
    JOIN moodle.mdl_context x ON x.instanceid = e.courseid AND x.contextlevel = 50
    JOIN moodle.mdl_role_assignments ra ON ra.contextid = x.id AND ra.userid = ue.userid
    JOIN moodle.mdl_role r ON r.id = ra.roleid
   WHERE ue.status = 0 GROUP BY e.courseid, r.shortname;
CREATE OR REPLACE SQL SECURITY DEFINER VIEW v_entregas AS
  SELECT assignment AS tarea, status, COUNT(*) AS n, MAX(timemodified) AS ultima
    FROM moodle.mdl_assign_submission WHERE latest = 1 GROUP BY assignment, status;

-- Tareas con el plazo vencido y cuantas entregas faltan.
CREATE OR REPLACE SQL SECURITY DEFINER VIEW v_tareas_vencidas AS
  SELECT a.course AS curso, a.id AS tarea, a.name AS titulo, a.duedate AS vencimiento,
         COALESCE(m.n, 0) AS matriculados, COALESCE(s.n, 0) AS entregadas,
         GREATEST(COALESCE(m.n, 0) - COALESCE(s.n, 0), 0) AS pendientes
    FROM moodle.mdl_assign a
    LEFT JOIN v_matricula m ON m.curso = a.course AND m.rol = 'student'
    LEFT JOIN v_entregas s ON s.tarea = a.id AND s.status = 'submitted'
   WHERE a.duedate > 0 AND a.duedate < UNIX_TIMESTAMP();

REVOKE ALL PRIVILEGES, GRANT OPTION FROM `heliz_reader`@`%`;
GRANT SELECT ON heliz_vistas.* TO `heliz_reader`@`%`;
FLUSH PRIVILEGES;
