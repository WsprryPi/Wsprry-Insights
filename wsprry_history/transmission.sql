-- Compact identity and invalidation witnesses outlive analytical raw retention.
CREATE TABLE wsprry_history.frame_witness (
 frame_key text NOT NULL,digest text NOT NULL,expired boolean NOT NULL DEFAULT false,
 PRIMARY KEY(frame_key,digest)
);
INSERT INTO wsprry_history.frame_witness(frame_key,digest) SELECT frame_key,digest FROM wsprry_history.frame_evidence;
CREATE FUNCTION wsprry_history.remember_frame() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='DELETE' THEN
   UPDATE wsprry_history.frame_witness SET expired=true WHERE frame_key=OLD.frame_key AND digest=OLD.digest;
 ELSE
   INSERT INTO wsprry_history.frame_witness(frame_key,digest) VALUES(NEW.frame_key,NEW.digest) ON CONFLICT DO NOTHING;
 END IF;
 RETURN NULL;
END $$;
CREATE TRIGGER retain_frame_identity AFTER INSERT OR DELETE ON wsprry_history.frame_evidence
 FOR EACH ROW EXECUTE FUNCTION wsprry_history.remember_frame();
CREATE OR REPLACE VIEW wsprry_history.completed AS
SELECT e.* FROM wsprry_history.frame_evidence e
WHERE completed AND NOT EXISTS (
    SELECT FROM wsprry_history.frame_witness f WHERE f.frame_key=e.frame_key AND (f.digest<>e.digest OR f.expired)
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
-- The ingestion process requires a separate, unbacked-up activation secret.
-- Restore into a closed service, reconcile station grants, then issue a new fence.
CREATE TABLE wsprry_history.ingestion_fence (singleton boolean PRIMARY KEY CHECK(singleton), digest bytea NOT NULL);
CREATE TABLE wsprry_history.station (
 pi text PRIMARY KEY CHECK(pi ~ '^[0-9a-f]{32}$'), label text NOT NULL, evidence text NOT NULL CHECK(evidence<>''),
 enabled boolean NOT NULL DEFAULT true, enrolled_at timestamptz NOT NULL DEFAULT now(), administrator name DEFAULT session_user
);
CREATE TABLE wsprry_history.station_key (
 key_id text PRIMARY KEY CHECK(key_id ~ '^[0-9a-f]{32}$'), pi text REFERENCES wsprry_history.station NOT NULL,
 digest bytea NOT NULL CHECK(octet_length(digest)=32), issued timestamptz NOT NULL DEFAULT now(),
 expires timestamptz NOT NULL DEFAULT now()+interval '90 days', retired timestamptz,
 replaces text REFERENCES wsprry_history.station_key, first_delivery timestamptz,
 suspect_from timestamptz, suspect_until timestamptz
);
CREATE TABLE wsprry_history.pico_grant (
 pico text NOT NULL CHECK(pico ~ '^[0-9a-f]{32}$'), assignment text PRIMARY KEY CHECK(assignment ~ '^[0-9a-f]{32}$'),
 pi text REFERENCES wsprry_history.station NOT NULL, epoch wsprry_history.uint64 NOT NULL,
 commissioned text NOT NULL CHECK(commissioned<>''), opened timestamptz NOT NULL DEFAULT now(),
 closed timestamptz, retired_evidence text, incarnation text, last_position bigint, drain_until timestamptz,
 CHECK((closed IS NULL AND retired_evidence IS NULL AND last_position IS NULL AND drain_until IS NULL AND incarnation IS NULL)
    OR (closed IS NOT NULL AND retired_evidence IS NOT NULL AND retired_evidence<>'' AND incarnation IS NOT NULL
    AND incarnation ~ '^[0-9a-f]{32}$' AND last_position IS NOT NULL AND last_position>=0 AND drain_until IS NOT NULL
    AND drain_until BETWEEN closed AND closed+interval '7 days'))
);
CREATE UNIQUE INDEX pico_current_assignment ON wsprry_history.pico_grant(pico) WHERE closed IS NULL;
CREATE TABLE wsprry_history.delivery (
 pi text REFERENCES wsprry_history.station NOT NULL,id text NOT NULL, digest text NOT NULL,
 key_id text REFERENCES wsprry_history.station_key NOT NULL,received timestamptz NOT NULL DEFAULT clock_timestamp(),
 lane text NOT NULL,position text,policy text,kind text NOT NULL, sample bigint NOT NULL,
 PRIMARY KEY(pi,id)
);
CREATE TABLE wsprry_history.delivery_conflict (
 pi text NOT NULL,id text NOT NULL,digest text NOT NULL,key_id text REFERENCES wsprry_history.station_key NOT NULL,
 received timestamptz NOT NULL DEFAULT now(),PRIMARY KEY(pi,id,digest), FOREIGN KEY(pi,id) REFERENCES wsprry_history.delivery
);
CREATE TABLE wsprry_history.station_health (
 pi text NOT NULL,id text NOT NULL,detail jsonb NOT NULL,PRIMARY KEY(pi,id),
 FOREIGN KEY(pi,id) REFERENCES wsprry_history.delivery
);
CREATE TABLE wsprry_history.clock_qualification (
 pi text NOT NULL,boot text NOT NULL,first_ns wsprry_history.uint64 NOT NULL,last_ns wsprry_history.uint64 NOT NULL,
 evidence text NOT NULL CHECK(evidence<>''),CHECK(first_ns<=last_ns), PRIMARY KEY(pi,boot,first_ns)
);
CREATE VIEW wsprry_history.transmission_timeline AS
WITH frames AS (
 SELECT c.*,frame_key::jsonb->>0 AS family,frame_key::jsonb->>1 AS executor,frame_key::jsonb->>2 AS boot,
 (body#>>'{start_observed,realtime,value,ns}')::numeric AS observed_ns,
 coalesce(body#>>'{context,planned_start_utc_ns,value}',body->>'planned_start_utc_ns')::numeric AS planned_ns
 FROM wsprry_history.completed c
), qualified AS (
 SELECT f.*, EXISTS(SELECT FROM wsprry_history.clock_qualification q WHERE q.pi=f.executor AND q.boot=f.boot
 AND f.observed_ns BETWEEN q.first_ns AND q.last_ns) AS clock_ok FROM frames f
)
SELECT frame_key, digest, family, executor,boot,coalesce(body#>>'{context,mode}',body->>'mode') AS mode,
 CASE WHEN clock_ok THEN 'observed start' WHEN planned_ns IS NOT NULL THEN 'scheduled slot' ELSE 'undated' END AS placement,
 to_timestamp((CASE WHEN clock_ok THEN observed_ns ELSE planned_ns END / 1000000000)::double precision) AS event_time,
 observed_ns,planned_ns, coalesce(body#>'{terminal,selector}',body->'selector',body#>'{frame,selector}') AS selector,
 coalesce(body#>>'{context,wspr,value,payload50,value}',body#>>'{frame,payload50}') AS payload50,
 coalesce(body#>>'{context,wspr,value,frame_callsign,value}',body#>>'{frame,encoded_call}') AS callsign,
 body#>>'{context,backend}' AS backend,body->>'cleanup' AS cleanup,band,
 coalesce(body#>>'{start_observed,monotonic,value,ns}',body->>'start_monotonic_ns') AS start_monotonic_ns,
 coalesce(body#>>'{terminal_observed,monotonic,value,ns}',body->>'end_monotonic_ns') AS end_monotonic_ns,
 coalesce(body#>'{context,wspr,value}',body->'frame') AS wspr_frame, family||'.'||executor AS executor_key
FROM qualified;
CREATE VIEW wsprry_history.collection_health AS
SELECT d.pi,d.lane,d.received,d.id,d.position,d.policy,d.kind,to_timestamp(d.sample) AS station_sample,
 h.detail->>'state' AS reachability,(h.detail->>'backlog')::bigint AS backlog,(h.detail->>'unknown_loss')::boolean AS unknown_loss,h.detail->>'reason' AS reason,
 h.detail->>'baseline' AS baseline,h.detail->'coverage' AS coverage,h.detail->>'first' AS first_position,
 h.detail->>'previous' AS previous_position,h.detail->>'head' AS source_head,h.detail->>'watermark' AS watermark
FROM wsprry_history.delivery d JOIN wsprry_history.station_health h USING(pi,id);
-- Subtract distinct matching sequence numbers, without expanding UInt64 ranges.
CREATE VIEW wsprry_history.pico_gap_coverage AS
WITH gaps AS (SELECT n.pi,n.evidence->>'pico' AS pico,n.evidence->>'position' AS position,n.evidence->>'kind' AS kind,
 EXISTS(SELECT FROM wsprry_history.observation_notice c WHERE c.pi=n.pi AND c.evidence->>'kind'='gap_conflict'
 AND (c.evidence->>'pico',c.evidence->>'assignment',c.evidence->>'epoch',c.evidence->>'boot',c.evidence->>'sequence')=
 (n.evidence->>'pico',n.evidence->>'assignment',n.evidence->>'epoch',n.evidence->>'boot',n.evidence->>'sequence')) AS disputed,
 CASE WHEN n.evidence->>'kind'='gap' AND jsonb_typeof(n.evidence#>'{gap,missing_at_receipt}')='array'
 THEN coalesce((SELECT sum((pair->>1)::numeric-(pair->>0)::numeric+1-
  (SELECT count(DISTINCT r.receipt_key::jsonb->>5) FROM wsprry_history.receipt r
   WHERE r.boot_generation=n.evidence->>'boot_generation' AND
   (r.receipt_key::jsonb->>0,r.receipt_key::jsonb->>1,r.receipt_key::jsonb->>2,r.receipt_key::jsonb->>3,r.receipt_key::jsonb->>4)=
   (n.pi,n.evidence->>'pico',n.evidence->>'assignment',n.evidence->>'epoch',n.evidence->>'boot')
   AND (r.receipt_key::jsonb->>5)::numeric BETWEEN (pair->>0)::numeric AND (pair->>1)::numeric))
 FROM jsonb_array_elements(n.evidence#>'{gap,missing_at_receipt}') pair),0) END AS remaining
FROM wsprry_history.observation_notice n WHERE n.evidence ? 'pico')
SELECT pi,pico,position,kind,disputed,CASE WHEN NOT disputed THEN remaining END AS remaining FROM gaps;
CREATE VIEW wsprry_history.transmission_executor AS
SELECT DISTINCT executor,executor_key FROM wsprry_history.transmission_timeline
UNION SELECT pi,'pi.'||pi FROM wsprry_history.station
UNION SELECT pico,'pico.'||pico FROM wsprry_history.pico_grant;
CREATE VIEW wsprry_history.transmission_origin AS
SELECT DISTINCT frame_key,pi,position FROM wsprry_history.evidence_origin;
CREATE VIEW wsprry_history.health_executor AS
SELECT pi,pi AS executor,'pi.'||pi AS executor_key FROM wsprry_history.station
UNION SELECT pi,pico,'pico.'||pico FROM wsprry_history.pico_grant;

ALTER TABLE wsprry_history.station ADD COLUMN lock_only boolean NOT NULL DEFAULT true CHECK(lock_only);
ALTER TABLE wsprry_history.ingestion_fence ADD COLUMN lock_only boolean NOT NULL DEFAULT true CHECK(lock_only);
ALTER TABLE wsprry_history.pico_grant ADD COLUMN lock_only boolean NOT NULL DEFAULT true CHECK(lock_only);
CREATE VIEW wsprry_history.station_delivery_health AS
SELECT s.pi,s.label,s.enabled,max(d.received) AS last_delivery,
 CASE WHEN NOT s.enabled THEN 'disabled' WHEN max(d.received) IS NULL THEN 'never received'
 WHEN max(d.received)<now()-interval '10 minutes' THEN 'overdue' ELSE 'recent' END AS delivery_state
FROM wsprry_history.station s LEFT JOIN wsprry_history.delivery d USING(pi) GROUP BY s.pi;

CREATE VIEW wsprry_history.delivery_provenance AS
 SELECT d.pi,d.id,d.digest,d.key_id,d.position,d.policy,d.received,
 k.suspect_from IS NOT NULL AND d.received>=k.suspect_from AND (k.suspect_until IS NULL OR d.received<k.suspect_until) AS suspect
 FROM wsprry_history.delivery d JOIN wsprry_history.station_key k USING(key_id);

ALTER TABLE wsprry_history.pico_grant ADD COLUMN suspended boolean NOT NULL DEFAULT false;
CREATE TABLE wsprry_history.recovery_review (
 reviewed timestamptz DEFAULT now(), administrator name DEFAULT session_user,pi text, decision text NOT NULL,evidence text NOT NULL
);
