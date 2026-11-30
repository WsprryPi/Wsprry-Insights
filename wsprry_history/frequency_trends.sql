-- Supersede archived numerical settings from estimator 1. Retain its evidence.
CREATE OR REPLACE VIEW wsprry_history.frequency_history AS
 SELECT id,executor_key,first_slot,until_slot,generated_at,expires_at,estimator,parent_id,
 CASE WHEN package IS NULL OR now()>=retain_until THEN 'evidence expired'
 WHEN parent_id IS NOT NULL AND NOT EXISTS(SELECT FROM wsprry_history.frequency_run fit WHERE fit.id=r.parent_id
   AND fit.package IS NOT NULL AND fit.retain_until>now() AND r.parent_token=wsprry_history.frequency_token(fit.executor_key,fit.first_slot,fit.until_slot))
 THEN 'fitting evidence changed or expired'
 WHEN estimator<>'consensus/2' THEN 'estimator superseded'
 WHEN token<>wsprry_history.frequency_token(executor_key,first_slot,until_slot) THEN 'evidence changed'
 WHEN now()>=expires_at THEN 'stale' ELSE 'current' END AS validity,
 result - 'suggestion' AS analysis FROM wsprry_history.frequency_run r;
