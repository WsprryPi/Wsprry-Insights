CREATE VIEW wsprry_history.publication_gaps AS
SELECT pi, evidence->>'scope' AS stream_scope, evidence->>'lane' AS lane,
       (evidence->>'first_ordinal')::numeric AS first_ordinal,
       (evidence->>'last_ordinal')::numeric AS last_ordinal,
       (evidence->>'publications')::numeric AS missing_publications,
       NULL::numeric AS missed_transmissions
FROM wsprry_history.observation_notice
WHERE evidence->>'reason'='source_window' AND evidence ? 'first_ordinal';
