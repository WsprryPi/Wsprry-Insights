-- Owner-reviewed analytical evidence. None of these relations is a station interface.
CREATE TABLE wsprry_history.decoder_frequency (
 source text NOT NULL CHECK(source IN ('live','wd')), decoder text NOT NULL,
 first_slot bigint NOT NULL, until_slot bigint NOT NULL CHECK(until_slot>first_slot),
 basis text NOT NULL CHECK(basis IN ('center','tone-zero')),
 quantum_hz numeric NOT NULL CHECK(quantum_hz>0 AND quantum_hz<=100 AND (source<>'live' OR quantum_hz>=1)),
 evidence text NOT NULL CHECK(evidence<>''), PRIMARY KEY(source,decoder,first_slot)
);
CREATE TABLE wsprry_history.frequency_epoch (
 epoch text PRIMARY KEY,executor_key text NOT NULL,boot text NOT NULL,assignment text NOT NULL,
 backend text NOT NULL,profile text NOT NULL,oscillator text NOT NULL,
 reference_mode text NOT NULL,correction_mode text NOT NULL,manual_ppb integer NOT NULL CHECK(manual_ppb BETWEEN -100000 AND 100000),
 stationary boolean NOT NULL,first_slot bigint NOT NULL,until_slot bigint NOT NULL CHECK(until_slot>first_slot),
 evidence text NOT NULL CHECK(evidence<>''), CHECK(epoch<>'' AND oscillator<>'' AND profile<>'' AND backend<>'' AND boot ~ '^[0-9a-f]{32}$')
);
-- End an epoch early when facts change. Replacing previously attested
-- settings in place would silently reinterpret every existing binding.
CREATE FUNCTION wsprry_history.frequency_epoch_edit() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF (to_jsonb(NEW)-'until_slot') IS DISTINCT FROM (to_jsonb(OLD)-'until_slot') OR NEW.until_slot>OLD.until_slot THEN
  RAISE EXCEPTION 'changed settings or an extension require a new epoch';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER frequency_epoch_edit BEFORE UPDATE ON wsprry_history.frequency_epoch
 FOR EACH ROW EXECUTE FUNCTION wsprry_history.frequency_epoch_edit();
CREATE TABLE wsprry_history.frequency_binding (
 frame_key text NOT NULL,digest text NOT NULL,epoch text NOT NULL REFERENCES wsprry_history.frequency_epoch,
 observed_start numeric NOT NULL CHECK(observed_start BETWEEN 0 AND 4294967295),
 utc_error_s numeric NOT NULL CHECK(utc_error_s BETWEEN 0 AND 120),
 realization_bound_hz numeric NOT NULL CHECK(realization_bound_hz BETWEEN 0 AND 100),
 synthesis_evidence text NOT NULL CHECK(synthesis_evidence<>''),realized_tones_nhz bigint[],
 CHECK(realized_tones_nhz IS NULL OR (array_ndims(realized_tones_nhz)=1 AND cardinality(realized_tones_nhz)=4
 AND array_position(realized_tones_nhz,NULL) IS NULL AND 0<ALL(realized_tones_nhz))), PRIMARY KEY(frame_key,digest),
 FOREIGN KEY(frame_key,digest) REFERENCES wsprry_history.frame_evidence ON DELETE CASCADE
);
CREATE TABLE wsprry_history.frequency_method (
 backend text NOT NULL,profile text NOT NULL, mapping text NOT NULL,
 ref_a text NOT NULL,ref_b text NOT NULL,corroborator text NOT NULL,
 path_bound_hz numeric NOT NULL CHECK(path_bound_hz BETWEEN 0 AND 100),
 step_ppb integer NOT NULL CHECK(step_ppb BETWEEN 1 AND 100000),
 max_delta_ppb integer NOT NULL CHECK(max_delta_ppb BETWEEN 1 AND 100000),
 approved_from bigint NOT NULL,approved_until bigint NOT NULL CHECK(approved_until>approved_from),
 evidence text NOT NULL CHECK(evidence<>''), PRIMARY KEY(backend,profile),
 CHECK(ref_a<>ref_b AND corroborator<>ref_a AND corroborator<>ref_b)
);
CREATE TABLE wsprry_history.frequency_confirmation (
 executor_key text PRIMARY KEY,epoch text NOT NULL REFERENCES wsprry_history.frequency_epoch,
 confirmed_at bigint NOT NULL,valid_until bigint NOT NULL CHECK(valid_until>confirmed_at),
 evidence text NOT NULL CHECK(evidence<>'')
);
CREATE TABLE wsprry_history.frequency_generation (singleton boolean PRIMARY KEY CHECK(singleton),revision bigint NOT NULL);
INSERT INTO wsprry_history.frequency_generation VALUES(true,1);
CREATE TABLE wsprry_history.frequency_executor_revision(executor_key text PRIMARY KEY,revision bigint NOT NULL);
CREATE FUNCTION wsprry_history.frequency_frame_changed() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
 SET search_path=pg_catalog,wsprry_history,pg_temp AS $$
DECLARE k jsonb;
BEGIN
 FOR k IN SELECT DISTINCT v::jsonb FROM (VALUES(OLD.frame_key),(NEW.frame_key)) AS keys(v) WHERE v IS NOT NULL LOOP
   INSERT INTO frequency_executor_revision VALUES ((k->>0)||'.'||(k->>1),1)
    ON CONFLICT(executor_key) DO UPDATE SET revision=frequency_executor_revision.revision+1;
 END LOOP;
 RETURN NULL;
END $$;
REVOKE ALL ON FUNCTION wsprry_history.frequency_frame_changed() FROM PUBLIC;
CREATE TRIGGER frequency_frame_change AFTER INSERT OR UPDATE OR DELETE ON wsprry_history.frame_witness
 FOR EACH ROW EXECUTE FUNCTION wsprry_history.frequency_frame_changed();
CREATE TRIGGER frequency_binding_change AFTER INSERT OR UPDATE OR DELETE ON wsprry_history.frequency_binding
 FOR EACH ROW EXECUTE FUNCTION wsprry_history.frequency_frame_changed();
CREATE FUNCTION wsprry_history.frequency_changed() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
 SET search_path=pg_catalog,wsprry_history,pg_temp AS $$ BEGIN
 UPDATE frequency_generation SET revision=revision+1; RETURN NULL; END $$;
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['decoder_frequency','frequency_epoch','frequency_method','frequency_confirmation',
 'receiver_period','receiver_reference','station_revision','clock_qualification','station','pico_grant'] LOOP
 EXECUTE format('CREATE TRIGGER frequency_changed AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE ON wsprry_history.%I FOR EACH STATEMENT EXECUTE FUNCTION wsprry_history.frequency_changed()',t);
 END LOOP;
END $$;
CREATE TRIGGER frequency_frame_truncate AFTER TRUNCATE ON wsprry_history.frame_witness FOR EACH STATEMENT EXECUTE FUNCTION wsprry_history.frequency_changed();
CREATE TRIGGER frequency_binding_truncate AFTER TRUNCATE ON wsprry_history.frequency_binding FOR EACH STATEMENT EXECUTE FUNCTION wsprry_history.frequency_changed();
CREATE TRIGGER frequency_raw_change AFTER DELETE OR UPDATE OF body,digest OR TRUNCATE ON wsprry_history.spot_revision
 FOR EACH STATEMENT EXECUTE FUNCTION wsprry_history.frequency_changed();
CREATE TRIGGER frequency_raw_change AFTER DELETE OR UPDATE OF body,digest OR TRUNCATE ON wsprry_history.extended_revision
 FOR EACH STATEMENT EXECUTE FUNCTION wsprry_history.frequency_changed();
REVOKE ALL ON FUNCTION wsprry_history.frequency_changed() FROM PUBLIC;

-- A preparation or receipt supports only its own physical occurrence. A latest
-- configuration cannot fill an absent execution binding.
CREATE VIEW wsprry_history.frequency_input AS
SELECT f.executor_key,f.boot,f.frame_key,f.digest,f.frame_id,f.cycle,f.band,f.run_id,f.matcher,
 f.unavailable,f.coverage,f.wspr_frame,f.callsign,f.backend AS observed_backend,f.family,
 fe.nominal_nhz,fe.dial_nhz,fe.placement_nhz,fe.correction,fe.profile AS observed_profile,
 c.report,c.candidate,raw.body AS raw_report,body.body AS terminal,
 EXISTS(SELECT FROM wsprry_history.frequency_epoch rival WHERE rival.executor_key=e.executor_key AND rival.epoch<>e.epoch
  AND rival.first_slot<=span.last_s AND span.first_s<rival.until_slot) AS epoch_conflict,
 to_jsonb(b) AS binding,to_jsonb(e) AS epoch_info,to_jsonb(m) AS method,
 dc.items AS conventions, dev.items AS receivers, refs.items AS refs,
 (SELECT array_agg(DISTINCT receipt_key::jsonb->>2 ORDER BY receipt_key::jsonb->>2)
  FROM wsprry_history.receipt rr JOIN wsprry_history.pico_grant g
   ON (g.pi,g.pico,g.assignment,g.epoch::text)=(rr.receipt_key::jsonb->>0,rr.receipt_key::jsonb->>1,rr.receipt_key::jsonb->>2,rr.receipt_key::jsonb->>3)
   WHERE rr.frame_key=f.frame_key) AS assignments
FROM wsprry_history.linked_frame f JOIN wsprry_history.frequency_evidence fe USING(frame_key,digest)
JOIN wsprry_history.frame_evidence body USING(frame_key,digest)
LEFT JOIN wsprry_history.linked_candidate c ON c.frame_id=f.frame_id AND c.run_id=f.run_id
LEFT JOIN wsprry_history.reception_revision raw ON raw.source=c.report->>'source'
 AND raw.id=(c.report->>'id')::numeric AND raw.site_key=c.report#>>'{report_key,2}'
 AND raw.receiver=c.report#>>'{report_key,3}' AND raw.digest=decode(c.report->>'revision','hex')
LEFT JOIN wsprry_history.frequency_binding b ON (b.frame_key,b.digest)=(f.frame_key,f.digest)
LEFT JOIN wsprry_history.frequency_epoch e ON e.epoch=b.epoch AND (e.executor_key,e.boot)=(f.executor_key,f.boot)
CROSS JOIN LATERAL (SELECT coalesce(b.observed_start-b.utc_error_s,f.cycle) AS first_s,
 coalesce(b.observed_start+b.utc_error_s+110.592,f.cycle+119.999999999) AS last_s) span
LEFT JOIN wsprry_history.frequency_method m ON (m.backend,m.profile)=(e.backend,e.profile)
LEFT JOIN LATERAL (SELECT jsonb_agg(to_jsonb(x) ORDER BY first_slot) AS items FROM wsprry_history.decoder_frequency x
 WHERE x.source=raw.source AND x.decoder=raw.body->>'version' AND x.first_slot<=span.last_s AND span.first_s<x.until_slot) dc ON true
LEFT JOIN LATERAL (SELECT jsonb_agg(to_jsonb(x) ORDER BY valid_from,device) AS items FROM wsprry_history.receiver_period x
 WHERE raw.source='wd' AND x.site=raw.site_key AND x.receiver=raw.receiver AND x.band=f.band
 AND x.valid_from<=span.last_s AND span.first_s<x.valid_until) dev ON true
LEFT JOIN LATERAL (SELECT jsonb_agg(to_jsonb(x) ORDER BY valid_from,reference_id) AS items FROM wsprry_history.receiver_reference x
 WHERE jsonb_array_length(dev.items)=1 AND x.device=dev.items#>>'{0,device}' AND x.valid_from<=span.last_s AND span.first_s<x.valid_until) refs ON true
WHERE f.mode='wspr';

CREATE FUNCTION wsprry_history.frequency_token(ex text,lo bigint,hi bigint) RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,wsprry_history,pg_temp AS $$
 SELECT encode(sha256(convert_to(jsonb_build_array(
 (SELECT revision FROM frequency_generation),(SELECT to_jsonb(m) FROM match_epoch m),
 (SELECT jsonb_agg(jsonb_build_array(slot,band,dirty,run_id,generation) ORDER BY slot,band)
  FROM match_window WHERE slot>=lo AND slot<hi),
 (SELECT revision FROM frequency_executor_revision WHERE executor_key=ex)
 )::text,'UTF8')),'hex')
$$;
CREATE TABLE wsprry_history.frequency_run (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, executor_key text NOT NULL,first_slot bigint NOT NULL,until_slot bigint NOT NULL,
 generated_at timestamptz NOT NULL DEFAULT statement_timestamp(),expires_at timestamptz NOT NULL,
 retain_until timestamptz NOT NULL,token text NOT NULL,estimator text NOT NULL,result jsonb NOT NULL,
 package jsonb, parent_id bigint REFERENCES wsprry_history.frequency_run,parent_token text, CHECK(until_slot>first_slot)
);
CREATE INDEX frequency_run_executor ON wsprry_history.frequency_run(executor_key,id DESC);
CREATE VIEW wsprry_history.frequency_history AS
 SELECT id,executor_key,first_slot,until_slot,generated_at,expires_at,estimator,parent_id,
 CASE WHEN package IS NULL OR now()>=retain_until THEN 'evidence expired'
 WHEN parent_id IS NOT NULL AND NOT EXISTS(SELECT FROM wsprry_history.frequency_run fit WHERE fit.id=r.parent_id
   AND fit.package IS NOT NULL AND fit.retain_until>now() AND r.parent_token=wsprry_history.frequency_token(fit.executor_key,fit.first_slot,fit.until_slot))
 THEN 'fitting evidence changed or expired'
 WHEN estimator<>'consensus/1' THEN 'estimator superseded'
 WHEN token<>wsprry_history.frequency_token(executor_key,first_slot,until_slot) THEN 'evidence changed'
 WHEN now()>=expires_at THEN 'stale' ELSE 'current' END AS validity,
 result - 'suggestion' AS analysis FROM wsprry_history.frequency_run r;
CREATE VIEW wsprry_history.frequency_advisory AS
 SELECT h.*,CASE WHEN h.validity='current' THEN r.result->'suggestion' END AS suggestion
 FROM wsprry_history.frequency_history h JOIN wsprry_history.frequency_run r USING(id);
