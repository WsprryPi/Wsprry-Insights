-- One locked work item per planned report cycle and band. A writer dirties the
-- same item in its evidence transaction. Readers suppress superseded decisions.
CREATE TABLE wsprry_history.match_run (
 run_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 slot bigint NOT NULL, band smallint NOT NULL, matcher text NOT NULL,
 reconciled_at timestamptz NOT NULL DEFAULT clock_timestamp(), evidence jsonb NOT NULL
);
CREATE INDEX match_run_window ON wsprry_history.match_run(slot,band,run_id);
CREATE TABLE wsprry_history.match_epoch (
 singleton boolean PRIMARY KEY CHECK(singleton), generation bigint NOT NULL, matcher_version integer NOT NULL
);
INSERT INTO wsprry_history.match_epoch VALUES(true,1,1);
CREATE TABLE wsprry_history.match_window (
 slot bigint NOT NULL,band smallint NOT NULL,dirty boolean NOT NULL DEFAULT true,
 queued_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 generation bigint NOT NULL DEFAULT 0,run_id bigint REFERENCES wsprry_history.match_run,PRIMARY KEY(slot,band)
);
CREATE INDEX match_work ON wsprry_history.match_window(queued_at,slot,band) WHERE dirty;
CREATE TABLE wsprry_history.match_tolerance (
 source text NOT NULL CHECK(source IN ('live','wd')),reporter text NOT NULL,receiver text NOT NULL DEFAULT '',
 band smallint NOT NULL,first_slot bigint NOT NULL,until_slot bigint NOT NULL CHECK(until_slot>first_slot),
 hz numeric NOT NULL CHECK(hz BETWEEN 0 AND 1000),evidence text NOT NULL CHECK(evidence<>''),
 PRIMARY KEY(source,reporter,receiver,band,first_slot)
);
CREATE TABLE wsprry_history.match_frame_window (
 frame_key text NOT NULL,slot bigint NOT NULL,band smallint NOT NULL,PRIMARY KEY(frame_key,slot,band)
);
CREATE INDEX match_frame_cycle ON wsprry_history.match_frame_window(slot,band);
INSERT INTO wsprry_history.match_frame_window
 SELECT DISTINCT frame_key,slot,band FROM wsprry_history.frame_evidence WHERE slot IS NOT NULL AND band IS NOT NULL;

-- Unpositioned upstream loss has no qualified UTC bounds. Retain each distinct
-- loss witness per collecting station and stream, independently of raw age.
CREATE TABLE wsprry_history.match_source_loss (
 pi text NOT NULL,lane text NOT NULL,witness text NOT NULL,PRIMARY KEY(pi,lane,witness)
);
CREATE TABLE wsprry_history.match_gap_bounds (
 executor text NOT NULL,witness text NOT NULL,first_slot bigint NOT NULL,until_slot bigint NOT NULL,
 evidence text NOT NULL CHECK(evidence<>''),CHECK(first_slot%120=0 AND until_slot%120=0 AND until_slot>first_slot),
 PRIMARY KEY(executor,witness),CHECK(witness NOT LIKE 'sticky/%')
);
CREATE VIEW wsprry_history.match_gaps AS
SELECT 'pi.'||pi AS executor,witness FROM wsprry_history.match_source_loss WHERE lane='native'
UNION SELECT 'pico.'||g.pico,l.witness FROM wsprry_history.match_source_loss l
 JOIN wsprry_history.pico_grant g USING(pi) WHERE l.lane='pico'
UNION SELECT 'pico.'||pico,pi||'/'||position FROM wsprry_history.pico_gap_coverage
 WHERE (kind='gap' AND (remaining IS NULL OR remaining>0)) OR kind IN ('gap_conflict','incomplete_frame');

CREATE FUNCTION wsprry_history.queue_match(s bigint,b smallint) RETURNS void LANGUAGE sql
SET search_path=pg_catalog,wsprry_history,pg_temp AS $$
 INSERT INTO match_window(slot,band) SELECT s,b WHERE s IS NOT NULL AND b IS NOT NULL
 ON CONFLICT(slot,band) DO UPDATE SET dirty=true,queued_at=clock_timestamp() WHERE NOT match_window.dirty
$$;
CREATE FUNCTION wsprry_history.match_changed() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,wsprry_history,pg_temp AS $$
DECLARE r record; first_loss boolean;
BEGIN
 IF TG_TABLE_NAME IN ('frame_evidence','frame_witness') THEN
   IF TG_TABLE_NAME='frame_evidence' AND TG_OP<>'DELETE' THEN
     IF NEW.slot IS NOT NULL AND NEW.band IS NOT NULL THEN
       INSERT INTO match_frame_window VALUES(NEW.frame_key,NEW.slot,NEW.band) ON CONFLICT DO NOTHING;
     END IF;
   END IF;
   FOR r IN SELECT slot,band FROM match_frame_window WHERE frame_key=coalesce(NEW.frame_key,OLD.frame_key)
     ORDER BY 1,2 LOOP PERFORM queue_match(r.slot,r.band); END LOOP;
 ELSIF TG_TABLE_NAME IN ('spot','fetch_window','rx_scan') THEN
   IF TG_OP<>'INSERT' THEN PERFORM queue_match(OLD.slot,OLD.band); END IF;
   IF TG_OP<>'DELETE' THEN PERFORM queue_match(NEW.slot,NEW.band); END IF;
 ELSIF TG_TABLE_NAME IN ('spot_revision','extended_revision') THEN
   -- A second digest disputes the identity in every window where it appeared.
   IF TG_TABLE_NAME='spot_revision' THEN
     FOR r IN SELECT DISTINCT (body->>'slot')::bigint/120*120 AS s,(body->>'band')::smallint AS b
       FROM spot_revision WHERE id=NEW.id ORDER BY 1,2 LOOP PERFORM queue_match(r.s,r.b); END LOOP;
   ELSE
     FOR r IN SELECT DISTINCT (body->>'slot')::bigint/120*120 AS s,(body->>'band')::smallint AS b
       FROM extended_revision WHERE (id,site,receiver)=(NEW.id,NEW.site,NEW.receiver) ORDER BY 1,2
       LOOP PERFORM queue_match(r.s,r.b); END LOOP;
   END IF;
 ELSIF TG_TABLE_NAME='publication_binding' THEN
   FOR r IN SELECT DISTINCT e.slot,e.band FROM publication_binding p JOIN match_frame_window e USING(frame_key)
     WHERE (p.pi,p.position)=(NEW.pi,NEW.position) ORDER BY 1,2 LOOP PERFORM queue_match(r.slot,r.band); END LOOP;
 ELSIF TG_TABLE_NAME IN ('receipt','receipt_conflict') THEN
   FOR r IN SELECT DISTINCT e.slot,e.band FROM receipt p JOIN match_frame_window e USING(frame_key)
     WHERE p.receipt_key=NEW.receipt_key ORDER BY 1,2 LOOP PERFORM queue_match(r.slot,r.band); END LOOP;
   IF TG_TABLE_NAME='receipt' THEN
    IF EXISTS(SELECT FROM observation_notice n JOIN pico_gap_coverage g
     ON g.pi=n.pi AND g.position=n.evidence->>'position'
     WHERE n.pi=NEW.receipt_key::jsonb->>0 AND n.evidence->>'kind'='gap' AND g.remaining=0
     AND (n.evidence->>'pico',n.evidence->>'assignment',n.evidence->>'epoch',n.evidence->>'boot',n.evidence->>'boot_generation')=
     (NEW.receipt_key::jsonb->>1,NEW.receipt_key::jsonb->>2,NEW.receipt_key::jsonb->>3,NEW.receipt_key::jsonb->>4,NEW.boot_generation)
     AND EXISTS(SELECT FROM jsonb_array_elements(CASE WHEN jsonb_typeof(n.evidence#>'{gap,missing_at_receipt}')='array'
       THEN n.evidence#>'{gap,missing_at_receipt}' ELSE '[]'::jsonb END) bounds
       WHERE (NEW.receipt_key::jsonb->>5)::numeric BETWEEN (bounds->>0)::numeric AND (bounds->>1)::numeric)) THEN
     UPDATE match_epoch SET generation=generation+1 WHERE singleton;
    END IF;
   END IF;
 ELSIF TG_TABLE_NAME='observation_notice' THEN
   IF NEW.evidence->>'kind' IN ('gap','gap_conflict','incomplete_frame') THEN
     UPDATE match_epoch SET generation=generation+1 WHERE singleton;
   ELSIF NEW.evidence ? 'coverage' AND NEW.evidence ? 'stream' OR NEW.evidence#>>'{record,kind}'='loss' THEN
     INSERT INTO match_source_loss VALUES(NEW.pi,'native',NEW.digest) ON CONFLICT DO NOTHING RETURNING true INTO first_loss;
   END IF;
 ELSIF TG_TABLE_NAME='station_health' THEN
   INSERT INTO match_source_loss SELECT NEW.pi,lane,CASE WHEN kind='health' THEN 'sticky/'||coalesce(regexp_replace(position,'[.][^.]+$',''),'unknown')||'/'||
      coalesce(NEW.detail#>>'{coverage,loss_epoch}','unknown') ELSE NEW.id END FROM delivery WHERE pi=NEW.pi AND id=NEW.id
    AND (kind='loss' OR (kind='boundary' AND NEW.detail->>'reason' IN ('expired','reset'))
     OR NEW.detail->>'unknown_loss'='true') ON CONFLICT DO NOTHING RETURNING true INTO first_loss;
 ELSE
   -- Rare administrator edits can change enrollment, overlap, source scope, or qualification.
   UPDATE match_epoch SET generation=generation+1 WHERE singleton;
 END IF;
 IF first_loss THEN UPDATE match_epoch SET generation=generation+1 WHERE singleton; END IF;
 RETURN NULL;
END $$;
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['frame_evidence','frame_witness','spot','fetch_window','rx_scan'] LOOP
  EXECUTE format('CREATE TRIGGER match_dirty AFTER INSERT OR UPDATE OR DELETE ON wsprry_history.%I FOR EACH ROW EXECUTE FUNCTION wsprry_history.match_changed()',t);
 END LOOP;
 FOREACH t IN ARRAY ARRAY['extended_revision','publication_binding','receipt','receipt_conflict','observation_notice','station_health'] LOOP
  EXECUTE format('CREATE TRIGGER match_dirty AFTER INSERT ON wsprry_history.%I FOR EACH ROW EXECUTE FUNCTION wsprry_history.match_changed()',t);
 END LOOP;
 FOREACH t IN ARRAY ARRAY['call_period','receiver_period','reception_replica','match_tolerance','match_gap_bounds','pico_grant'] LOOP
  EXECUTE format('CREATE TRIGGER match_dirty AFTER INSERT OR UPDATE OR DELETE ON wsprry_history.%I FOR EACH STATEMENT EXECUTE FUNCTION wsprry_history.match_changed()',t);
 END LOOP;
END $$;
CREATE TRIGGER match_dirty AFTER INSERT OR UPDATE OF first_scan ON wsprry_history.spot_revision
 FOR EACH ROW EXECUTE FUNCTION wsprry_history.match_changed();
REVOKE ALL ON FUNCTION wsprry_history.match_changed() FROM PUBLIC;
INSERT INTO wsprry_history.match_source_loss
 SELECT pi,'native',digest FROM wsprry_history.observation_notice
 WHERE (evidence ? 'coverage' AND evidence ? 'stream') OR evidence#>>'{record,kind}'='loss';
INSERT INTO wsprry_history.match_source_loss
 SELECT DISTINCT pi,lane,CASE WHEN kind='health' THEN 'sticky/'||coalesce(regexp_replace(position,'[.][^.]+$',''),'unknown')||'/'||
 coalesce(coverage->>'loss_epoch','unknown') ELSE id END FROM wsprry_history.collection_health
 WHERE kind='loss' OR (kind='boundary' AND reason IN ('expired','reset')) OR unknown_loss
 ON CONFLICT DO NOTHING;
INSERT INTO wsprry_history.match_window(slot,band)
 SELECT slot,band FROM wsprry_history.frame_evidence WHERE slot IS NOT NULL AND band IS NOT NULL
 UNION SELECT (body->>'slot')::bigint/120*120,(body->>'band')::smallint FROM wsprry_history.reception_revision
 UNION SELECT slot,band FROM wsprry_history.rx_scan UNION SELECT slot,band FROM wsprry_history.fetch_window;

-- A current whole-band snapshot is authoritative for that window. Independently
-- enrolled scheduled revisions retain B's disputed and exact-replica semantics.
CREATE VIEW wsprry_history.match_input_report AS
SELECT 'live'::text AS source,s.id,''::text AS site_key,''::text AS receiver,s.slot,s.band,s.body,
 encode(sha256(convert_to(s.body::text,'UTF8')),'hex') AS digest,coalesce(d.parser,'slot-v1') AS parser,
 d.first_scan AS scan_id,coalesce(d.disputed,false) AS disputed,d.callsign,
 o.overlap AS overlap,o.reception_key,true AS in_snapshot
FROM wsprry_history.spot s LEFT JOIN wsprry_history.reception_detail d ON
 d.source='live' AND d.id=s.id AND d.body=s.body
LEFT JOIN wsprry_history.reception_overlap o ON o.source=d.source AND o.id=d.id AND o.digest=d.digest
UNION ALL
SELECT d.source,d.id,d.site_key,d.receiver,d.cycle,d.band,d.body,encode(d.digest,'hex'),d.parser,d.first_scan,
 d.disputed,d.callsign,o.overlap,o.reception_key,false
FROM wsprry_history.reception_detail d LEFT JOIN wsprry_history.reception_overlap o
 USING(source,id,site_key,receiver,digest)
WHERE (d.parser<>'slot-v1' OR d.first_scan IS NOT NULL) AND NOT EXISTS(SELECT FROM wsprry_history.spot s WHERE d.source='live' AND d.id=s.id AND d.body=s.body);

CREATE VIEW wsprry_history.match_invalidation AS
 SELECT f.frame_key,'expired evidence' AS reason,f.digest AS witness FROM wsprry_history.frame_witness f WHERE expired
 UNION ALL SELECT f.frame_key,'contradictory frame',f.digest FROM wsprry_history.frame_witness f
 WHERE EXISTS(SELECT FROM wsprry_history.frame_witness w WHERE w.frame_key=f.frame_key AND w.digest<>f.digest)
 UNION ALL SELECT r.frame_key,'receipt conflict',r.receipt_key FROM wsprry_history.receipt r JOIN wsprry_history.receipt_conflict c USING(receipt_key)
 UNION ALL SELECT r.frame_key,'receipt binding conflict',r.receipt_key FROM wsprry_history.receipt r WHERE EXISTS
 (SELECT FROM wsprry_history.receipt q WHERE q.receipt_key=r.receipt_key AND (q.frame_key,q.boot_generation)<>(r.frame_key,r.boot_generation))
 UNION ALL SELECT r.frame_key,'boot generation conflict',r.receipt_key FROM wsprry_history.receipt r WHERE EXISTS
 (SELECT FROM wsprry_history.receipt q WHERE q.frame_key=r.frame_key AND q.boot_generation<>r.boot_generation)
 UNION ALL SELECT p.frame_key,'publication conflict',p.pi||'/'||p.position FROM wsprry_history.publication_binding p WHERE p.frame_key<>'' AND EXISTS
 (SELECT FROM wsprry_history.publication_binding q WHERE (q.pi,q.position)=(p.pi,p.position) AND (q.frame_key,q.receipt_key)<>(p.frame_key,p.receipt_key));
CREATE VIEW wsprry_history.match_current AS
 SELECT r.* FROM wsprry_history.match_window w JOIN wsprry_history.match_run r USING(run_id)
 CROSS JOIN wsprry_history.match_epoch epoch WHERE NOT w.dirty AND w.generation=epoch.generation;

-- The timeline supplies the population, including non-WSPR and undated completions.
CREATE VIEW wsprry_history.linked_frame AS
SELECT t.*,encode(sha256(convert_to(t.frame_key,'UTF8')),'hex') AS frame_id,e.slot AS cycle,
 r.run_id,r.matcher,r.reconciled_at,f.item->'coverage' AS coverage,f.item->'summary' AS summary,
 f.item->>'parent' AS parent,CASE WHEN t.mode<>'wspr' THEN 'not applicable'
 WHEN e.slot IS NULL OR e.band IS NULL THEN 'incomplete frame evidence'
 WHEN r.run_id IS NULL THEN 'pending reconciliation' END AS unavailable
FROM wsprry_history.transmission_timeline t JOIN wsprry_history.frame_evidence e USING(frame_key,digest)
LEFT JOIN wsprry_history.match_current r ON (r.slot,r.band)=(e.slot,e.band)
LEFT JOIN LATERAL (SELECT item FROM jsonb_array_elements(r.evidence->'frames') item WHERE item->'key'=t.frame_key::jsonb) f ON true;
CREATE VIEW wsprry_history.linked_report AS
SELECT r.slot,r.band,r.run_id,r.reconciled_at,r.matcher,p.item AS report,to_timestamp(r.slot) AS event_time FROM wsprry_history.match_current r
 CROSS JOIN LATERAL jsonb_array_elements(r.evidence->'spots') p(item);
CREATE VIEW wsprry_history.linked_candidate AS
SELECT r.*,c.item AS candidate,c.item->>'frame_id' AS frame_id
FROM wsprry_history.linked_report r CROSS JOIN LATERAL jsonb_array_elements(r.report->'support') c(item);
