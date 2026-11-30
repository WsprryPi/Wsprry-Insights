# Frequency consensus and manual settings

Use the frequency report to inspect how far receiver decodes fall from an individual transmitter’s accepted WSPR frequency. A positive offset means the receiver reported high. Transmitter error, receiver error, propagation, and decoder effects can all contribute. The **Manual setting** panel explains whether independent evidence supports a numerical change. The standard installation has no approved receiver chains, decoder conventions, or backend methods.

## Analyze an observation window

Use the Insights database connection from the [combined-view guide](combined.md). Initialize the schema and reconcile any pending associations. Select one physical executor and up to 24 hours of even-minute UTC cycles. The end is exclusive. Each analysis accepts up to 4,096 candidate rows, including rejections. Shorten a dense window if it exceeds the limit.

```sh
python -m wsprry_history init
python -m wsprry_history reconcile --limit 100
python -m wsprry_history frequency --executor "pico.${PICO_ID}" \
    --from 2025-01-01T00:00:00Z --until 2025-01-01T04:00:00Z
```

The default command reads a consistent database snapshot. Add `--publish` as the Insights archive owner to save the result for Grafana. This writes a bounded evidence package to the Insights database. Import the [Frequency consensus dashboard](https://github.com/WsprryPi/Wsprry-Insights/blob/main/grafana/frequency.json), select the data source and executor, and choose a range that includes the **publication time**. The plot points use frame cycles. The dashboard shows the latest publication in the selected range. Grant its login only the published view.

```sql
GRANT USAGE ON SCHEMA wsprry_history TO history_viewer;
GRANT SELECT ON wsprry_history.frequency_advisory TO history_viewer;
```

**Apparent offset by frame** gives each receiver path one vote. The receiver table includes out-of-window candidates, source revisions, signed offsets in Hz and ppm, reporting steps, and exclusion reasons. **Stable receiver cohorts** compares only identical receiver populations within one evidenced settings epoch and band. A sparse or unbound epoch can still have frame diagnostics. **Reference support and uncertainty** shows the two qualified chains, common frames, corroborating support, temporal blocks, and additive error budget. The two bands have different Hz-per-ppm scales.

## Supply reviewed evidence

The database owner records facts established independently of the estimate. None of these tables polls a station. Preserve original records behind evidence references for the lifetime of each publication. An unverified operator assumption leaves the corresponding qualification absent.

| Insights relation | Evidence needed |
| --- | --- |
| `decoder_frequency` | Exact source and raw decoder version, effective interval, center or tone-zero basis, verified nearest-step quantization in Hz, and evidence. Ordinary integer-Hz reports require a step of at least 1 Hz. A provider field’s decimal precision alone does not establish resolution. Missing or overlapping conventions withhold the residual. |
| `receiver_period` and `receiver_reference` | Dated site, receiver, and physical device from reception collection. For each reference, document its actual oscillator chain, active receiver configuration, frequency accuracy in Hz, lock or bounded holdover, and validity through the entire execution enclosure. Give systems sharing an oscillator the same reference identity. |
| `frequency_epoch` | Physical executor, boot, authorized assignment, backend/profile, actual oscillator and reference mode, correction mode, and frozen manual setting in ppb. Record stationarity and the interval during which these facts hold. A new setting starts a new epoch. An existing epoch can be ended early. |
| `frequency_binding` | Independent preparation/realization and timing evidence for this exact physical frame key and terminal digest. Supply observed UTC start, its error in seconds, a conservative synthesis error bound in Hz, and the supporting reference. Optionally record all four backend-modeled tones in nHz on the comparable RF basis. Planned time alone cannot establish the observed start. |
| `frequency_method` | Independently reviewed backend/profile mapping, two physical reference devices and a corroborator, a defensible common path-error bound in Hz, permitted manual setting step and maximum delta in ppb, effective dates, and approval record. Approval covers the decoder, synthesis and propagation conditions on both 20 m and 40 m, and the estimator’s use of worst-case bounds. |
| `frequency_confirmation` | An authorized current-baseline observation of the same physical executor and epoch, confirmation UTC, validity end, and evidence. A heartbeat or a receipt from an earlier execution cannot supply this observation. |

For a WSPR-2 center of 14,097,100 Hz, requested tone zero is 14,097,097.802734375 Hz. The four tones are 1.46484375 Hz apart. Insights compares the reported frequency with the documented target and divides the signed difference by nominal center to obtain ppm. The package separates requested tones, available software realization, and the report. A modeled realization is distinct from measured RF. The receiver roster, conventions, and evidence intervals use epoch seconds unless the column explicitly specifies nanoseconds.

## Interpret a suggestion or evaluation

A manual suggestion requires all gates in the [acceptance record](https://github.com/WsprryPi/Wsprry-Insights/blob/main/engineering/development/slice-e-frequency.md). The separate 20 m and 40 m series must support a consistent ppm error, two documented independent references, a corroborator on both chronological blocks, and the same frozen transmitter settings. Ordinary wspr.live reports can support apparent offsets. They supply no verified frequency-reference vote.

Each qualified numerical result names the exact setting, its baseline, the signed delta, and the resulting replacement value in ppb. Positive correction lowers programmed RF for the two modeled Pico manual paths. The view checks evidence currency and expiry before showing that value. Recheck the baseline through the station’s authorized workflow when considering any manual change.

To compare a separately applied change, create and confirm its new epoch, collect an independent later window, and run the same command with `--evaluate PRIOR_ID`. The evaluation reports the new residual and uncertainty, including results near zero. A new suggestion requires its own analysis.

`python -m wsprry_history frequency-review ID` replays a retained publication using its original evidence and estimator. It reports present validity and reproducibility separately. A superseded estimator masks the setting and requires its original code for replay. The archive caps packages at 16 MiB and eligibility for replay at 30 days. After expiration, the database owner can reclaim package storage with the following statement. Preserve the result and its reason for historical inspection.

```sql
UPDATE wsprry_history.frequency_run SET package=NULL
WHERE retain_until<=now() AND package IS NOT NULL;
```
