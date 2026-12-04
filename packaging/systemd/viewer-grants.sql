GRANT USAGE ON SCHEMA wsprry_history TO history_viewer;
GRANT SELECT ON wsprry_history.reception_filters, wsprry_history.reception_detail,
 wsprry_history.reception_coverage, wsprry_history.reception_overlap,
 wsprry_history.transmission_timeline, wsprry_history.transmission_executor,
 wsprry_history.transmission_origin, wsprry_history.health_executor,
 wsprry_history.collection_health, wsprry_history.station_delivery_health,
 wsprry_history.publication_gaps, wsprry_history.pico_gap_coverage, wsprry_history.linked_frame, wsprry_history.linked_report,
 wsprry_history.linked_candidate, wsprry_history.match_current, wsprry_history.frequency_advisory TO history_viewer;
GRANT SELECT ON wsprry_history.frequency_evidence TO history_viewer;
GRANT SELECT (frame_key,digest,epoch) ON wsprry_history.frequency_binding TO history_viewer;
GRANT SELECT (epoch,executor_key,boot,first_slot,until_slot,reference_mode,manual_ppb) ON wsprry_history.frequency_epoch TO history_viewer;
GRANT SELECT ON wsprry_history.wd10_coverage, wsprry_history.wd10_decodes TO history_viewer;
