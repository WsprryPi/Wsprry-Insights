-- Reception is attributed to a dated reported callsign, never to a transmitter.
CREATE TABLE wsprry_history.call_period (
    callsign varchar(24) NOT NULL, reported_as varchar(24) NOT NULL,
    band smallint NOT NULL, valid_from bigint NOT NULL, valid_until bigint NOT NULL,
    CHECK (callsign ~ '^[A-Z0-9/]+$' AND reported_as ~ '^(<([A-Z0-9/]+)>|[A-Z0-9/]+)$'),
    CHECK (band IN (-1,0,1,3,5,7,10,14,18,21,24,28,50,70,144,432,1296)),
    CHECK (valid_from>=0 AND valid_until<=4294967280 AND valid_until>valid_from AND valid_from%120=0 AND valid_until%120=0),
    PRIMARY KEY (callsign,reported_as,band,valid_from)
);
CREATE TABLE wsprry_history.receiver_period (
    site varchar(32) NOT NULL, receiver varchar(64) NOT NULL, device varchar(96) NOT NULL,
    band smallint NOT NULL, valid_from bigint NOT NULL, valid_until bigint NOT NULL, evidence varchar(256) NOT NULL,
    CHECK (site ~ '^[A-Za-z0-9_./-]+$' AND receiver ~ '^[A-Za-z0-9_./-]+$' AND device<>'' AND evidence<>''),
    CHECK (band IN (-1,0,1,3,5,7,10,14,18,21,24,28,50,70,144,432,1296)),
    CHECK (valid_from>=0 AND valid_until<=4294967280 AND valid_until>valid_from AND valid_from%120=0 AND valid_until%120=0),
    PRIMARY KEY (site,receiver,band,valid_from,device)
);
CREATE TABLE wsprry_history.receiver_reference (
    device varchar(96) NOT NULL, reference_id varchar(96) NOT NULL,
    valid_from bigint NOT NULL, valid_until bigint NOT NULL,
    state text NOT NULL CHECK (state IN ('candidate','verified','suspect','expired')),
    lock_state text NOT NULL CHECK (lock_state IN ('locked','qualified_holdover','unknown','unlocked')),
    uncertainty_hz numeric CHECK (uncertainty_hz>=0 AND uncertainty_hz<'Infinity'::numeric),
    evidence varchar(256) NOT NULL CHECK (evidence<>''),
    CHECK(valid_until>valid_from), PRIMARY KEY(device,reference_id,valid_from)
);
CREATE FUNCTION wsprry_history.rx_scope(s bigint,b integer,provider text) RETURNS jsonb
LANGUAGE sql STABLE AS $$
 SELECT jsonb_build_object('calls',coalesce((SELECT jsonb_agg(DISTINCT reported_as ORDER BY reported_as)
   FROM wsprry_history.call_period WHERE band=b AND s>=valid_from AND s<valid_until),'[]'),
   'receivers',CASE WHEN provider='wd' THEN coalesce((SELECT jsonb_agg(DISTINCT jsonb_build_array(site,receiver)
   ORDER BY jsonb_build_array(site,receiver)) FROM wsprry_history.receiver_period
   WHERE band=b AND s>=valid_from AND s<valid_until),'[]'::jsonb) ELSE '[]'::jsonb END)
$$;
CREATE TABLE wsprry_history.rx_scan (
    scan_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, source text NOT NULL CHECK(source IN ('live','wd')),
    slot bigint NOT NULL, band smallint NOT NULL, scope jsonb NOT NULL, scope_digest bytea NOT NULL,
    lane text NOT NULL CHECK(lane IN ('live','recent','backfill')), state text NOT NULL DEFAULT 'pending',
    attempted_at timestamptz, last_success timestamptz, retry_at timestamptz,
    requests integer NOT NULL DEFAULT 0, bytes_read bigint NOT NULL DEFAULT 0, row_count integer,
    detail varchar(400), attempts integer NOT NULL DEFAULT 0, UNIQUE(source,slot,band,scope_digest,lane)
);
CREATE INDEX rx_scan_queue ON wsprry_history.rx_scan(source,lane,retry_at,slot);
CREATE TABLE wsprry_history.rx_provider (
    source text PRIMARY KEY, resume_at timestamptz
);
INSERT INTO wsprry_history.rx_provider(source) VALUES ('live'),('wd');
CREATE TABLE wsprry_history.rx_request (
    source text NOT NULL, started_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX rx_request_budget ON wsprry_history.rx_request(source,started_at);

ALTER TABLE wsprry_history.spot_revision ADD COLUMN parser text NOT NULL DEFAULT 'slot-v1',
    ADD COLUMN first_scan bigint REFERENCES wsprry_history.rx_scan;
CREATE TABLE wsprry_history.extended_revision (
    id wsprry_history.uint64 NOT NULL, site varchar(32) NOT NULL, receiver varchar(64) NOT NULL,
    digest bytea NOT NULL, body jsonb NOT NULL, observed_at timestamptz NOT NULL,
    parser text NOT NULL DEFAULT 'rx-ext-v1', first_scan bigint REFERENCES wsprry_history.rx_scan, PRIMARY KEY(id,site,receiver,digest)
);
CREATE INDEX spot_revision_window ON wsprry_history.spot_revision (((body->>'slot')::bigint),((body->>'band')::integer));
CREATE INDEX extended_revision_window ON wsprry_history.extended_revision (((body->>'slot')::bigint),((body->>'band')::integer));

-- An operator can link exact, independently established replicas. A callsign,
-- rounded frequency, or matching numeric ID alone does not prove replication.
CREATE TABLE wsprry_history.reception_replica (
    ordinary_id numeric(20,0) NOT NULL, ordinary_digest bytea NOT NULL,
    extended_id wsprry_history.uint64 NOT NULL, site varchar(32) NOT NULL, receiver varchar(64) NOT NULL,
    extended_digest bytea NOT NULL, evidence varchar(256) NOT NULL CHECK(evidence<>''),
    PRIMARY KEY(ordinary_id,ordinary_digest), UNIQUE(extended_id,site,receiver,extended_digest),
    FOREIGN KEY(ordinary_id,ordinary_digest) REFERENCES wsprry_history.spot_revision(id,digest),
    FOREIGN KEY(extended_id,site,receiver,extended_digest) REFERENCES wsprry_history.extended_revision(id,site,receiver,digest)
);
CREATE VIEW wsprry_history.reception_revision AS
SELECT 'live'::text AS source,id,''::text AS site_key,''::text AS receiver,digest,body,observed_at,parser,first_scan,
 count(*) OVER (PARTITION BY id)>1 AS disputed FROM wsprry_history.spot_revision
UNION ALL SELECT 'wd',id,site,receiver,digest,body,observed_at,parser,first_scan,
 count(*) OVER (PARTITION BY id,site,receiver)>1 FROM wsprry_history.extended_revision;

CREATE FUNCTION wsprry_history.grid_center(locator text, latitude boolean) RETURNS double precision
LANGUAGE sql IMMUTABLE STRICT AS $$
 SELECT CASE WHEN upper(locator) ~ '^[A-R]{2}[0-9]{2}([A-X]{2})?$' THEN
 CASE WHEN latitude THEN -90 + 10*(ascii(substr(upper(locator),2,1))-65) + substr(locator,4,1)::int
    + CASE length(locator) WHEN 4 THEN 0.5 ELSE (ascii(substr(upper(locator),6,1))-65+0.5)/24 END
 ELSE -180 + 20*(ascii(substr(upper(locator),1,1))-65) + 2*substr(locator,3,1)::int
    + CASE length(locator) WHEN 4 THEN 1 ELSE (ascii(substr(upper(locator),5,1))-65+0.5)/12 END END END
$$;

CREATE VIEW wsprry_history.reception_detail AS
WITH parsed AS (
 SELECT r.*, (body->>'slot')::bigint AS epoch,(body->>'band')::int AS band,
 body->>'rx_sign' AS reporter,body->>'tx_sign' AS reported_as,body->>'rx_loc' AS rx_grid,body->>'tx_loc' AS tx_grid
 FROM wsprry_history.reception_revision r
), scoped AS (
 SELECT p.*, c.callsign, dev.device, coalesce(ref.status,'unavailable') AS reference_state,ref.reference_id,ref.reference_until,ref.uncertainty_hz,
 wsprry_history.grid_center(rx_grid,true) AS latitude,wsprry_history.grid_center(rx_grid,false) AS longitude,
 wsprry_history.grid_center(tx_grid,true) AS tx_lat,wsprry_history.grid_center(tx_grid,false) AS tx_lon
 FROM parsed p
 CROSS JOIN LATERAL (SELECT min(callsign) AS callsign FROM wsprry_history.call_period c
 WHERE c.reported_as=p.reported_as AND c.band=p.band AND p.epoch>=valid_from AND p.epoch<valid_until
 HAVING count(DISTINCT callsign)=1) c
 LEFT JOIN LATERAL (SELECT min(device) AS device,count(DISTINCT device) AS n FROM wsprry_history.receiver_period d
 WHERE p.source='wd' AND d.site=p.reporter AND d.receiver=p.receiver AND d.band=p.band
 AND p.epoch>=valid_from AND p.epoch<valid_until) dev ON true
 LEFT JOIN LATERAL (SELECT CASE WHEN count(*)=1 THEN min(CASE WHEN state='verified' AND
 (uncertainty_hz IS NULL OR lock_state NOT IN ('locked','qualified_holdover')) THEN 'unavailable' ELSE state END)
 ELSE 'unavailable' END AS status, CASE WHEN count(*)=1 THEN min(reference_id) END AS reference_id,
 CASE WHEN count(*)=1 THEN min(valid_until) END AS reference_until,
 CASE WHEN count(*)=1 THEN min(uncertainty_hz) END AS uncertainty_hz FROM wsprry_history.receiver_reference f
 WHERE f.device=dev.device AND p.epoch>=valid_from AND p.epoch<valid_until) ref ON true
 WHERE p.source='live' OR dev.n=1
)
SELECT s.*,to_timestamp(epoch) AS event_time,epoch/120*120 AS cycle,
 CASE WHEN (source='live' AND epoch>=1673913600 AND body->>'code'='1')
 OR (source='wd' AND body->>'wd_pkt_mode'='2') THEN 'WSPR-2'
 WHEN source='live' AND epoch<1673913600 THEN 'legacy/ambiguous' ELSE 'other/unknown' END AS mode,
 (body->>'snr')::int AS snr_db,
 CASE WHEN tx_lat IS NOT NULL AND latitude IS NOT NULL THEN
  6371.0088*2*asin(sqrt(least(1,power(sin(radians(latitude-tx_lat)/2),2)
  +cos(radians(tx_lat))*cos(radians(latitude))*power(sin(radians(longitude-tx_lon)/2),2)))) END AS distance_km,
 CASE WHEN tx_lat IS NOT NULL AND latitude IS NOT NULL AND (tx_lat,tx_lon)<>(latitude,longitude)
 AND NOT (abs(tx_lat+latitude)<1e-10 AND abs(abs(longitude-tx_lon)-180)<1e-10)
 THEN mod((360+degrees(atan2(sin(radians(longitude-tx_lon))*cos(radians(latitude)),
 cos(radians(tx_lat))*sin(radians(latitude))-sin(radians(tx_lat))*cos(radians(latitude))*cos(radians(longitude-tx_lon)))))::numeric,360) END AS bearing_deg
FROM scoped s;

CREATE VIEW wsprry_history.reception_overlap AS
WITH eligible AS (SELECT source,id,site_key,receiver,digest,callsign,cycle,event_time,band,reporter
 FROM wsprry_history.reception_detail WHERE NOT disputed AND mode='WSPR-2'),
paired AS (
 SELECT l.id AS ordinary_id,l.digest AS ordinary_digest,w.id AS extended_id,w.site_key,w.receiver,w.digest AS extended_digest
 FROM wsprry_history.reception_replica m JOIN eligible l ON l.source='live' AND (l.id,l.digest)=(m.ordinary_id,m.ordinary_digest)
 JOIN eligible w ON w.source='wd' AND (w.id,w.site_key,w.receiver,w.digest)=(m.extended_id,m.site,m.receiver,m.extended_digest)
 AND (l.callsign,l.cycle,l.band)=(w.callsign,w.cycle,w.band)
), links AS (
 SELECT 'live' AS source, ordinary_id AS id, '' AS site_key, '' AS receiver, ordinary_digest AS digest,
 ARRAY['wd',extended_id::text,site_key,receiver,encode(extended_digest,'hex')] AS reception_key FROM paired
 UNION ALL SELECT 'wd',extended_id,site_key,receiver,extended_digest,
 ARRAY['wd',extended_id::text,site_key,receiver,encode(extended_digest,'hex')] FROM paired
), classified AS (
 SELECT e.*, l.id IS NOT NULL AS linked,coalesce(l.reception_key,
 ARRAY[e.source,e.id::text,e.site_key,e.receiver,encode(e.digest,'hex')]) AS reception_key FROM eligible e LEFT JOIN links l USING (source,id,site_key,receiver,digest)
)
SELECT e.*, CASE WHEN linked THEN 'verified replica'
 WHEN min(source) FILTER (WHERE NOT linked) OVER cohort <> max(source) FILTER (WHERE NOT linked) OVER cohort
 THEN 'unresolved' ELSE 'single source' END AS overlap,
 (NOT linked OR e.source='wd') AS representative FROM classified e
 WINDOW cohort AS (PARTITION BY callsign,cycle,band,reporter);

-- Evaluate the query-time scope in the view owner's read context. A Grafana
-- viewer needs SELECT only on the published views, including for coverage.
CREATE VIEW wsprry_history.reception_coverage AS
SELECT j.source,to_timestamp(j.slot) AS event_time,j.band,c.callsign,j.lane,j.state,j.attempted_at,
 j.last_success,j.retry_at,j.row_count,j.requests,j.bytes_read,j.detail,
 CASE WHEN j.last_success IS NULL THEN 'never completed'
      WHEN j.last_success < now()-interval '2 hours' THEN 'stale'
      ELSE 'recently checked' END AS freshness, p.resume_at AS provider_resume_at,j.scan_id,j.scope_digest,j.scope
FROM wsprry_history.rx_scan j JOIN wsprry_history.rx_provider p USING(source)
 CROSS JOIN LATERAL (SELECT DISTINCT callsign FROM wsprry_history.call_period
 WHERE band=j.band AND j.slot>=valid_from AND j.slot<valid_until AND j.scope->'calls' ? reported_as::text) c
 WHERE j.scope->'calls'=(SELECT jsonb_agg(DISTINCT reported_as ORDER BY reported_as)
   FROM wsprry_history.call_period WHERE band=j.band AND j.slot>=valid_from AND j.slot<valid_until)
 AND (j.source='live' OR j.scope->'receivers'=coalesce((SELECT jsonb_agg(DISTINCT jsonb_build_array(site,receiver)
   ORDER BY jsonb_build_array(site,receiver)) FROM wsprry_history.receiver_period
   WHERE band=j.band AND j.slot>=valid_from AND j.slot<valid_until),'[]'::jsonb))
UNION ALL
SELECT 'live',to_timestamp(w.slot),w.band,c.callsign,'slot command',
 CASE WHEN w.error IS NULL THEN 'slot snapshot' ELSE 'error' END,w.checked_at,w.last_success,NULL,
 NULL,NULL,NULL,left(w.error,400)::varchar(400),CASE WHEN w.last_success IS NULL THEN 'never completed'
 WHEN w.last_success<now()-interval '2 hours' THEN 'stale' ELSE 'recently checked' END,NULL,NULL,NULL,NULL
FROM wsprry_history.fetch_window w CROSS JOIN LATERAL (SELECT DISTINCT callsign FROM wsprry_history.call_period
 WHERE band=w.band AND w.slot>=valid_from AND w.slot<valid_until) c;
CREATE VIEW wsprry_history.reception_filters AS SELECT DISTINCT callsign,band FROM wsprry_history.call_period;
