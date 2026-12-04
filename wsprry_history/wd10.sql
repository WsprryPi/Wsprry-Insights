-- A cache entry covers one transmitter spelling and the entire two-minute slot,
-- across bands. Multiple eligible slots share a single bounded HTTP request.
CREATE TABLE wsprry_history.wd10_slot (
    tx text NOT NULL, slot bigint NOT NULL CHECK (slot >= 0 AND slot % 120 = 0),
    state text NOT NULL DEFAULT 'pending' CHECK (state IN ('pending','running','complete','error')),
    attempted_at timestamptz, last_success timestamptz, row_count integer,
    detail text, batch_slots integer NOT NULL DEFAULT 30 CHECK (batch_slots BETWEEN 1 AND 30),
    PRIMARY KEY (tx,slot)
);
CREATE INDEX wd10_pending ON wsprry_history.wd10_slot(tx,attempted_at,slot) WHERE state <> 'complete';

-- This local key groups observations for review. WD10 supplies no confirmed
-- correction identifier. Distinct returned bodies and identical copies survive.
CREATE TABLE wsprry_history.wd10_group (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tx text NOT NULL, slot bigint NOT NULL, metres text NOT NULL, site text NOT NULL,
    receiver text NOT NULL, mode text NOT NULL, UNIQUE(tx,slot,metres,site,receiver,mode)
);

CREATE TABLE wsprry_history.wd10_capture (
    capture_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tx text NOT NULL, first_slot bigint NOT NULL, until_slot bigint NOT NULL,
    retrieved_at timestamptz NOT NULL DEFAULT clock_timestamp(), rows_returned integer NOT NULL
);
ALTER TABLE wsprry_history.wd10_slot ADD COLUMN capture_id bigint REFERENCES wsprry_history.wd10_capture;
CREATE TABLE wsprry_history.wd10_member (
    capture_id bigint REFERENCES wsprry_history.wd10_capture NOT NULL,
    id wsprry_history.uint64 NOT NULL, site varchar(32) NOT NULL, receiver varchar(64) NOT NULL,
    digest bytea NOT NULL, copies integer NOT NULL CHECK(copies>0),
    PRIMARY KEY(capture_id,id,site,receiver,digest),
    FOREIGN KEY(id,site,receiver,digest) REFERENCES wsprry_history.extended_revision
);

CREATE OR REPLACE VIEW wsprry_history.reception_detail AS
WITH parsed AS (
 SELECT r.*, (body->>'slot')::bigint AS epoch,(body->>'band')::int AS band,
 upper(body->>'rx_sign') AS reporter,body->>'tx_sign' AS reported_as,body->>'rx_loc' AS rx_grid,body->>'tx_loc' AS tx_grid
 FROM wsprry_history.reception_revision r
), scoped AS (
 SELECT p.*, c.callsign, dev.device, coalesce(ref.status,'unavailable') AS reference_state,ref.reference_id,ref.reference_until,ref.uncertainty_hz,
 CASE WHEN geometry.rx_valid THEN wsprry_history.grid_center(rx_grid,true) END AS latitude,CASE WHEN geometry.rx_valid THEN wsprry_history.grid_center(rx_grid,false) END AS longitude,
 CASE WHEN geometry.tx_valid THEN wsprry_history.grid_center(tx_grid,true) END AS tx_lat,
 CASE WHEN geometry.tx_valid THEN wsprry_history.grid_center(tx_grid,false) END AS tx_lon
 FROM parsed p
 CROSS JOIN LATERAL (SELECT p.parser<>'wd10-v1' OR (coalesce((p.body->>'rx_lat')::numeric,0) BETWEEN -90 AND 90 AND coalesce((p.body->>'rx_lon')::numeric,0) BETWEEN -180 AND 180) AS rx_valid,
   p.parser<>'wd10-v1' OR (coalesce((p.body->>'tx_lat')::numeric,0) BETWEEN -90 AND 90 AND coalesce((p.body->>'tx_lon')::numeric,0) BETWEEN -180 AND 180) AS tx_valid) geometry
 CROSS JOIN LATERAL (SELECT min(callsign) AS callsign FROM wsprry_history.call_period c
 WHERE c.reported_as=p.reported_as AND (c.band=p.band OR p.parser='wd10-v1') AND p.epoch>=valid_from AND p.epoch<valid_until
 HAVING count(DISTINCT callsign)=1) c
 LEFT JOIN LATERAL (SELECT CASE WHEN count(DISTINCT device)=1 THEN min(device) END AS device,count(DISTINCT device) AS n FROM wsprry_history.receiver_period d
 WHERE p.source='wd' AND upper(d.site)=p.reporter AND d.receiver=p.receiver AND d.band=p.band
 AND p.epoch>=valid_from AND p.epoch<valid_until) dev ON true
 LEFT JOIN LATERAL (SELECT CASE WHEN count(*)=1 THEN min(CASE WHEN state='verified' AND
 (uncertainty_hz IS NULL OR lock_state NOT IN ('locked','qualified_holdover')) THEN 'unavailable' ELSE state END)
 ELSE 'unavailable' END AS status, CASE WHEN count(*)=1 THEN min(reference_id) END AS reference_id,
 CASE WHEN count(*)=1 THEN min(valid_until) END AS reference_until,
 CASE WHEN count(*)=1 THEN min(uncertainty_hz) END AS uncertainty_hz FROM wsprry_history.receiver_reference f
 WHERE f.device=dev.device AND p.epoch>=valid_from AND p.epoch<valid_until) ref ON true
 WHERE (p.parser<>'wd10-v1' AND (p.source='live' OR dev.n=1))
 OR (p.parser='wd10-v1' AND EXISTS (SELECT FROM wsprry_history.wd10_slot j
 JOIN wsprry_history.wd10_member m USING(capture_id)
 WHERE j.tx=p.reported_as AND j.slot=p.epoch AND
 (m.id,m.site,m.receiver,m.digest)=(p.id,p.site_key,p.receiver,p.digest)))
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


CREATE VIEW wsprry_history.wd10_coverage AS
SELECT j.*,to_timestamp(slot) AS event_time,c.callsign
FROM wsprry_history.wd10_slot j
CROSS JOIN LATERAL (SELECT min(callsign) AS callsign FROM wsprry_history.call_period
 WHERE reported_as=j.tx AND j.slot>=valid_from AND j.slot<valid_until
 HAVING count(DISTINCT callsign)=1) c;

CREATE VIEW wsprry_history.wd10_decodes AS
SELECT j.callsign,c.tx,c.first_slot,c.until_slot,c.retrieved_at,m.copies,r.body,r.site,r.receiver,
       EXISTS (SELECT FROM wsprry_history.extended_revision other
        WHERE (other.id,other.site,other.receiver)=(r.id,r.site,r.receiver) AND other.digest<>r.digest) AS disputed,
       j.slot,j.event_time,(r.body->>'band')::integer AS band
FROM wsprry_history.wd10_coverage j JOIN wsprry_history.wd10_capture c USING(capture_id)
JOIN wsprry_history.wd10_member m USING(capture_id)
JOIN wsprry_history.extended_revision r USING(id,site,receiver,digest)
WHERE j.slot=(r.body->>'slot')::bigint;

-- An empty search or an unsuccessful repair can also change frame coverage.
CREATE FUNCTION wsprry_history.wd10_coverage_changed() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,wsprry_history,pg_temp AS $$
DECLARE b smallint;
BEGIN
 FOR b IN SELECT DISTINCT band FROM match_frame_window WHERE slot=NEW.slot ORDER BY band
 LOOP PERFORM queue_match(NEW.slot,b); END LOOP;
 RETURN NULL;
END $$;
CREATE TRIGGER wd10_coverage_changed AFTER INSERT OR UPDATE ON wsprry_history.wd10_slot
FOR EACH ROW EXECUTE FUNCTION wsprry_history.wd10_coverage_changed();

CREATE OR REPLACE VIEW wsprry_history.reception_coverage AS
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
 WHERE band=w.band AND w.slot>=valid_from AND w.slot<valid_until) c
UNION ALL
SELECT 'wd',j.event_time,b.band,j.callsign::varchar(24),'wd10',j.state,j.attempted_at,j.last_success,
 p.resume_at,CASE WHEN j.last_success IS NOT NULL THEN
   (SELECT coalesce(sum(d.copies),0)::integer FROM wsprry_history.wd10_decodes d
    WHERE d.tx=j.tx AND d.slot=j.slot AND d.band=b.band) END,
 NULL::integer,NULL::bigint,j.detail::varchar(400),
 CASE WHEN j.last_success IS NULL THEN 'never completed'
      WHEN j.last_success<now()-interval '2 hours' THEN 'stale' ELSE 'recently checked' END,
 p.resume_at,NULL::bigint,NULL::bytea,jsonb_build_object('calls',jsonb_build_array(j.tx),'all_receivers',true)
FROM wsprry_history.wd10_coverage j JOIN wsprry_history.rx_provider p ON p.source='wd'
CROSS JOIN LATERAL (SELECT DISTINCT band FROM wsprry_history.call_period
 WHERE reported_as=j.tx AND callsign=j.callsign AND j.slot>=valid_from AND j.slot<valid_until) b;
