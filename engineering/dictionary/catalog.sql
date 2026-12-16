-- Only metadata from the empty, initialized collector schema.
SELECT c.relname, c.relkind,
    (SELECT json_agg(json_build_array(
        a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull,
        CASE WHEN a.attidentity <> '' THEN 'identity'
             ELSE pg_get_expr(d.adbin, d.adrelid) END
    ) ORDER BY a.attnum)
    FROM pg_attribute a
    LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
    WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped),
    ARRAY(SELECT pg_get_constraintdef(oid) FROM pg_constraint
          WHERE conrelid = c.oid ORDER BY contype, conname),
    ARRAY(SELECT parent.relname FROM pg_constraint fk
          JOIN pg_class parent ON parent.oid = fk.confrelid
          WHERE fk.conrelid = c.oid AND fk.contype = 'f' ORDER BY fk.conname),
    ARRAY(SELECT DISTINCT b.relname FROM pg_rewrite r
          JOIN pg_depend p ON p.objid = r.oid AND p.classid = 'pg_rewrite'::regclass
              AND p.refclassid = 'pg_class'::regclass
          JOIN pg_class b ON b.oid = p.refobjid
          WHERE r.ev_class = c.oid AND b.oid <> c.oid AND b.relnamespace = c.relnamespace
          ORDER BY 1)
FROM pg_class c
WHERE c.relnamespace = 'wsprry_history'::regnamespace AND c.relkind IN ('r', 'v')
ORDER BY c.relname;
