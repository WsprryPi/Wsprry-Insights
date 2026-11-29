CREATE SCHEMA IF NOT EXISTS wsprry_history;
CREATE TABLE IF NOT EXISTS wsprry_history.frame_evidence (
    frame_key text NOT NULL,
    digest text NOT NULL,
    body jsonb NOT NULL,
    projection jsonb,
    slot bigint,
    band smallint,
    completed boolean NOT NULL,
    PRIMARY KEY (frame_key, digest)
);
CREATE INDEX IF NOT EXISTS frame_window ON wsprry_history.frame_evidence (slot, band);
CREATE TABLE IF NOT EXISTS wsprry_history.receipt (
    receipt_key text NOT NULL,
    frame_key text NOT NULL,
    boot_generation text NOT NULL,
    first_position text NOT NULL,
    PRIMARY KEY (receipt_key, frame_key, boot_generation)
);
CREATE INDEX IF NOT EXISTS receipt_by_frame ON wsprry_history.receipt (frame_key);
CREATE TABLE IF NOT EXISTS wsprry_history.receipt_conflict (receipt_key text PRIMARY KEY);
CREATE TABLE IF NOT EXISTS wsprry_history.observation_notice (
    pi text NOT NULL, digest text NOT NULL, evidence jsonb NOT NULL,
    PRIMARY KEY (pi, digest)
);
CREATE TABLE IF NOT EXISTS wsprry_history.spot (
    id numeric(20,0) PRIMARY KEY, slot bigint NOT NULL, band smallint NOT NULL, body jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS spot_window ON wsprry_history.spot(slot, band);
CREATE TABLE IF NOT EXISTS wsprry_history.fetch_window (
    slot bigint NOT NULL, band smallint NOT NULL, checked_at timestamptz NOT NULL,
    last_success timestamptz, error text, PRIMARY KEY (slot, band)
);
-- Positions identify immutable publications in each enrolled Pi's scoped stream.
-- Empty keys are compact witnesses for rows with no WSPR execution projection.
CREATE TABLE IF NOT EXISTS wsprry_history.publication_binding (
    pi text NOT NULL, position text NOT NULL, frame_key text NOT NULL, receipt_key text NOT NULL,
    PRIMARY KEY (pi, position, frame_key, receipt_key)
);
CREATE INDEX IF NOT EXISTS publication_by_frame ON wsprry_history.publication_binding(frame_key);
-- Earlier collector databases retained first positions for Pico receipts.
INSERT INTO wsprry_history.publication_binding
SELECT receipt_key::jsonb->>0, first_position, frame_key, receipt_key FROM wsprry_history.receipt
ON CONFLICT DO NOTHING;
INSERT INTO wsprry_history.publication_binding
SELECT pi, evidence->>'position', '', '' FROM wsprry_history.observation_notice
WHERE evidence ? 'position' ON CONFLICT DO NOTHING;
CREATE OR REPLACE VIEW wsprry_history.completed AS
SELECT e.* FROM wsprry_history.frame_evidence e
WHERE completed AND NOT EXISTS (
    SELECT FROM wsprry_history.frame_evidence f WHERE f.frame_key=e.frame_key AND f.digest<>e.digest
) AND NOT EXISTS (
    SELECT FROM wsprry_history.receipt r WHERE r.frame_key=e.frame_key AND (
        EXISTS (SELECT FROM wsprry_history.receipt_conflict c WHERE c.receipt_key=r.receipt_key)
        OR EXISTS (SELECT FROM wsprry_history.receipt s WHERE s.receipt_key=r.receipt_key AND (s.frame_key,s.boot_generation)<>(r.frame_key,r.boot_generation))
    )
) AND NOT EXISTS (
    SELECT FROM wsprry_history.publication_binding p WHERE p.frame_key=e.frame_key AND EXISTS (
        SELECT FROM wsprry_history.publication_binding q WHERE (q.pi,q.position)=(p.pi,p.position)
        AND (q.frame_key,q.receipt_key)<>(p.frame_key,p.receipt_key)
    )
);
