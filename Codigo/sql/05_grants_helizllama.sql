-- ===========================================================================
--  HelizLlama - devolver al rol `helizllama` los permisos que perdio
--
--  QUE PASO
--  --------
--  Las migraciones 02 y 04 recrearon una tabla y dos vistas, y al recrearlas
--  solo les devolvi los permisos de los roles de servicio (ingestor,
--  asistente, auditor). Me olvide de `helizllama`, que tenia arwdDxt sobre
--  todo el esquema.
--
--  No era cosmetico. El generador de la wiki se conecta como `helizllama` y
--  hace COUNT(*) sobre cada tabla; al toparse con la que no podia leer, la
--  transaccion quedo abortada y TODO lo que venia despues fallo en cascada
--  con "current transaction is aborted". Resultado: las paginas "20 - Base de
--  datos" y "50 - Seguridad" salieron vacias.
--
--  Se ejecuta como `postgres`:
--    sudo /home/helizllama/aplicar_sql.sh 05_grants_helizllama.sql --aplicar
-- ===========================================================================

\set ON_ERROR_STOP on

BEGIN;

-- Los tres objetos recreados.
GRANT ALL PRIVILEGES ON rag_chronology.activity_submission_stats TO helizllama;
GRANT ALL PRIVILEGES ON rag_chronology.v_course_chronology       TO helizllama;
GRANT ALL PRIVILEGES ON rag_dialogue.v_most_cited_documents      TO helizllama;

-- Y una pasada por todo el esquema, por si algo mas quedo descolgado en las
-- idas y venidas. Es idempotente: a lo que ya tiene permiso no le cambia nada.
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA rag_knowledge  TO helizllama;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA rag_chronology TO helizllama;
GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA rag_dialogue   TO helizllama;

COMMIT;

-- ---------------------------------------------------------------------------
-- Verificacion: ninguna fila deberia salir aqui.
-- ---------------------------------------------------------------------------
\echo
\echo '=== objetos donde helizllama AUN no puede leer (debe salir vacio) ==='
SELECT n.nspname || '.' || c.relname AS objeto,
       CASE c.relkind WHEN 'r' THEN 'tabla' ELSE 'vista' END AS tipo
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
 WHERE c.relkind IN ('r', 'v')
   AND n.nspname LIKE 'rag%'
   AND NOT has_table_privilege('helizllama', c.oid, 'SELECT')
 ORDER BY 1;
