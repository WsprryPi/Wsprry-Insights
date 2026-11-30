-- Run as the Insights owner. The service uses local PostgreSQL peer authentication.
GRANT USAGE ON SCHEMA wsprry_history TO "wsprry-history-ingest";
GRANT SELECT ON wsprry_history.station,wsprry_history.station_key,wsprry_history.ingestion_fence,
 wsprry_history.pico_grant,wsprry_history.frame_witness,wsprry_history.delivery TO "wsprry-history-ingest";
-- PostgreSQL row locks require an UPDATE privilege. These inert columns carry no authority.
GRANT UPDATE(lock_only) ON wsprry_history.station TO "wsprry-history-ingest";
GRANT UPDATE(lock_only) ON wsprry_history.ingestion_fence TO "wsprry-history-ingest";
GRANT UPDATE(lock_only) ON wsprry_history.pico_grant TO "wsprry-history-ingest";
GRANT UPDATE(first_delivery,retired) ON wsprry_history.station_key TO "wsprry-history-ingest";
GRANT INSERT ON wsprry_history.delivery,wsprry_history.delivery_conflict,wsprry_history.station_health,
 wsprry_history.frame_evidence,wsprry_history.frame_witness,wsprry_history.evidence_origin,wsprry_history.observation_notice,
 wsprry_history.publication_binding,wsprry_history.receipt_conflict,wsprry_history.receipt TO "wsprry-history-ingest";
