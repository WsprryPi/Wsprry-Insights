GRANT USAGE ON SCHEMA wsprry_history TO "wsprry-history-poll";
GRANT SELECT ON wsprry_history.call_period, wsprry_history.receiver_period,
 wsprry_history.completed, wsprry_history.fetch_window, wsprry_history.frame_evidence,
 wsprry_history.match_gaps, wsprry_history.match_gap_bounds, wsprry_history.match_tolerance,
 wsprry_history.match_input_report, wsprry_history.match_frame_window, wsprry_history.match_invalidation,
 wsprry_history.match_epoch, wsprry_history.match_window, wsprry_history.match_run,
 wsprry_history.rx_provider, wsprry_history.rx_request, wsprry_history.rx_scan,
 wsprry_history.spot_revision, wsprry_history.extended_revision TO "wsprry-history-poll";
GRANT UPDATE(resume_at) ON wsprry_history.rx_provider TO "wsprry-history-poll";
GRANT INSERT,DELETE ON wsprry_history.rx_request TO "wsprry-history-poll";
GRANT INSERT,UPDATE ON wsprry_history.rx_scan TO "wsprry-history-poll";
GRANT INSERT ON wsprry_history.spot_revision, wsprry_history.extended_revision,
 wsprry_history.match_run TO "wsprry-history-poll";
GRANT UPDATE(first_scan) ON wsprry_history.spot_revision TO "wsprry-history-poll";
GRANT UPDATE(matcher_version,generation) ON wsprry_history.match_epoch TO "wsprry-history-poll";
GRANT UPDATE(dirty,run_id,generation) ON wsprry_history.match_window TO "wsprry-history-poll";
-- PostgreSQL 17 permits SHARE locks for roster revalidation without granting roster writes.
GRANT MAINTAIN ON wsprry_history.call_period, wsprry_history.receiver_period TO "wsprry-history-poll";
GRANT SELECT,INSERT,UPDATE ON wsprry_history.wd10_slot, wsprry_history.wd10_group TO "wsprry-history-poll";
GRANT SELECT,INSERT ON wsprry_history.wd10_capture, wsprry_history.wd10_member TO "wsprry-history-poll";
GRANT SELECT ON wsprry_history.wd10_coverage TO "wsprry-history-poll";
