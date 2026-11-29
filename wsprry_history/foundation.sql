-- Applied once, in the same transaction as the schema version.
CREATE DOMAIN wsprry_history.uint64 AS numeric
    CHECK (VALUE = trunc(VALUE) AND VALUE BETWEEN 0 AND 18446744073709551615);

-- One authority supplies the dated history of a logical output path. Keep
-- competing versions even when a correction changes the interval or clock.
CREATE TABLE wsprry_history.station_revision (
    family text NOT NULL CHECK (family IN ('pi','pico')),
    executor text NOT NULL CHECK (executor ~ '^[0-9a-f]{32}$'),
    path varchar(64) NOT NULL CHECK (path <> ''),
    entry_id varchar(64) NOT NULL CHECK (entry_id <> ''),
    revision integer NOT NULL CHECK (revision > 0),
    clock text NOT NULL CHECK (clock IN ('utc','monotonic')),
    boot text NOT NULL CHECK ((clock='utc' AND boot='') OR (clock='monotonic' AND boot ~ '^[0-9a-f]{32}$')),
    first_ns wsprry_history.uint64 NOT NULL,
    until_ns wsprry_history.uint64 CHECK (until_ns > first_ns),
    uncertainty_ns wsprry_history.uint64 NOT NULL,
    source varchar(128) NOT NULL CHECK (source <> ''),
    recorded_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    hostname varchar(253),
    callsign varchar(32),
    site_locator varchar(8),
    antenna varchar(128),
    height_m numeric(16,6),
    orientation varchar(64),
    transmitter varchar(128),
    amplifier varchar(128),
    filters varchar(128),
    software_version varchar(64),
    utc_source varchar(64),
    rf_reference varchar(64),
    evidence_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY
);
CREATE INDEX station_revision_lookup ON wsprry_history.station_revision
    (family,executor,path,entry_id,revision DESC);

-- Caller supplies an independently qualified, inclusive frame enclosure in
-- this exact executor clock, already widened by its timing uncertainty.
CREATE FUNCTION wsprry_history.station_at(
    frame_family text, frame_executor text, frame_path text, frame_clock text,
    frame_boot text, earliest wsprry_history.uint64, latest wsprry_history.uint64
) RETURNS SETOF wsprry_history.station_revision LANGUAGE sql STABLE AS $$
    WITH versions AS (
        SELECT r.*, max(revision) OVER (PARTITION BY entry_id) AS newest
        FROM wsprry_history.station_revision r
        WHERE (family,executor,path)=(frame_family,frame_executor,frame_path)
    ), unique_versions AS (
        -- Arrival IDs and database times do not make identical retries disagree.
        SELECT DISTINCT ON (to_jsonb(v) - ARRAY['recorded_at','evidence_id']) v.*
        FROM versions v WHERE revision=newest
        ORDER BY to_jsonb(v) - ARRAY['recorded_at','evidence_id'], evidence_id
    ), current_rows AS (
        SELECT v.*, count(*) OVER (PARTITION BY entry_id) AS variants
        FROM unique_versions v
    ), intersecting AS (
        SELECT c.*, count(*) OVER () AS candidates
        FROM current_rows c
        WHERE (clock,boot)=(frame_clock,frame_boot)
          AND first_ns-uncertainty_ns <= latest
          AND (until_ns IS NULL OR until_ns+uncertainty_ns > earliest)
    )
    SELECT r.* FROM intersecting i JOIN wsprry_history.station_revision r USING (evidence_id)
    WHERE earliest <= latest AND candidates=1 AND variants=1
      -- Without a conversion, a calendar revision could overlap a device
      -- revision anywhere. Different boots of one monotonic clock are disjoint.
      AND NOT EXISTS (SELECT FROM current_rows WHERE clock <> frame_clock)
      AND earliest >= i.first_ns+i.uncertainty_ns
      AND (i.until_ns IS NULL OR latest < i.until_ns-i.uncertainty_ns)
$$;

-- Keep dependents on the same completed view when upgrading. A physical
-- occurrence must have one boot generation even across collecting Pis.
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
) AND NOT EXISTS (
    SELECT FROM wsprry_history.receipt r WHERE r.frame_key=e.frame_key
    GROUP BY r.frame_key HAVING min(r.boot_generation) <> max(r.boot_generation)
);

-- Expose only conflict-screened execution evidence. A missing term is kept
-- unknown. The Pico receipt does not identify its synthesizer or calibration.
CREATE VIEW wsprry_history.frequency_evidence AS
SELECT frame_key, digest,
       coalesce(body#>>'{context,mode}', body->>'mode') AS mode,
       body#>>'{context,backend}' AS backend, body#>'{context,profile}' AS profile,
       body#>'{context,correction}' AS correction,
       coalesce(body#>>'{context,frequency,value,nhz}', body#>>'{frame,nominal_center_nhz}')::numeric AS nominal_nhz,
       coalesce((body#>>'{context,wspr,value,nominal_dial_nhz,value}')::numeric,
                (body#>>'{frame,dial_hz}')::numeric*1000000000) AS dial_nhz,
       coalesce(body#>>'{context,wspr,value,placement_offset_nhz,value}',
                body#>>'{frame,placement_nhz}')::numeric AS placement_nhz
FROM wsprry_history.completed;

-- Position and body are separate replay domains. Earlier databases have no
-- trustworthy per-variant import time; reimport can establish a new sighting.
CREATE TABLE wsprry_history.evidence_origin (
    pi text NOT NULL, position text NOT NULL, frame_key text NOT NULL, receipt_key text NOT NULL, digest text NOT NULL,
    retained_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    parser_version smallint NOT NULL DEFAULT 1,
    PRIMARY KEY (pi,position,frame_key,receipt_key,digest),
    FOREIGN KEY (pi,position,frame_key,receipt_key) REFERENCES wsprry_history.publication_binding,
    FOREIGN KEY (frame_key,digest) REFERENCES wsprry_history.frame_evidence
);
CREATE INDEX origin_by_frame ON wsprry_history.evidence_origin(frame_key,digest);

-- The one-slot CLI still reports its latest successful snapshot. Keep distinct
-- source bodies for Slice B reconciliation when upstream content changes.
CREATE TABLE wsprry_history.spot_revision (
    id numeric(20,0) NOT NULL, body jsonb NOT NULL,
    observed_at timestamptz,
    CHECK (id BETWEEN 0 AND 18446744073709551615),
    digest bytea NOT NULL CHECK (octet_length(digest)=32),
    PRIMARY KEY (id,digest)
);
INSERT INTO wsprry_history.spot_revision
SELECT s.id,s.body,w.last_success,sha256(convert_to(s.body::text,'UTF8')) FROM wsprry_history.spot s
LEFT JOIN wsprry_history.fetch_window w USING (slot,band);
