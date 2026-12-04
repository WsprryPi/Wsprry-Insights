# Link a transmission to receiver reports

Open the transmission timeline, select a physical executor, then follow **View reports** on a completed row to inspect its receptions. On the combined dashboard, select **UTC** on another dated row to inspect that frame. The UTC range, executor selection, and PostgreSQL data source travel with the link. The **Reports** selector switches between wspr.live, SigMonD, and both. The station reception panels at the bottom cover all station-relevant reports in the UTC range. They include reports for which no local frame exists.

## Prepare and refresh the views

Run the schema upgrade as the Insights database owner, using the libpq connection settings for the target database. Run the offline worker to publish existing windows. Each call processes up to the specified number of windows. Repeat while work remains. The scheduled reception worker also reconciles up to 32 windows per pass.

```sh
python -m wsprry_history init
python -m wsprry_history reconcile --limit 100
```

Import both the [transmission timeline](https://github.com/WsprryPi/Wsprry-Insights/blob/main/grafana/transmission.json) and [combined dashboard](https://github.com/WsprryPi/Wsprry-Insights/blob/main/grafana/combined.json). Use the same PostgreSQL data source for each. Add these grants to the [timeline viewer grants](transmission.md#read-the-timeline).

```sql
GRANT SELECT ON wsprry_history.linked_frame, wsprry_history.linked_report,
    wsprry_history.linked_candidate, wsprry_history.match_current TO history_viewer;
```

To compare the CLI with the dashboard, select the same source, band, and cycle. The CLI reads the current evidence immediately. A changed window on the dashboard shows pending reconciliation until its next publication. The default slot report includes other calls heard in that band. The station filter uses dated enrollment, identity supported by a frame, and retained on-air spellings for that cycle.

```sh
python -m wsprry_history report --slot 2025-01-01T00:04:00Z --band 3 --sources both --station-only
```

## Read a selected frame

**Completed transmissions** uses the same physical rows and UTC placements as the transmission timeline. Undated completions have their own count. **Selected frame** shows the accepted call, payload, selector, parent run or job, and physical key. A later change to station settings has no effect on those fields. **Receiver reports** shows one row for each source report supporting the selected frame before frequency screening. Scroll the table horizontally to inspect SNR, the signed offset, tolerance, source key, and revision. A report supporting two frames appears under both. The station totals count its source identity once.

| Reception state | What the evidence supports |
| --- | --- |
| Matched | One physical frame has consistent identity, mode, cycle, band, and power, passes the receiver screen, and has no unresolved competing executor. A known match stays visible through a partial retrieval. |
| Ambiguous | Multiple physical frames fit, or a collection gap could hide another executor. Inspect the candidate list and coverage blockers. |
| Unassigned candidate reports | A report supports the frame before the receiver screen, but its offset, disputed revision, or decoder expansion prevents a confirmed assignment. |
| No reports collected | The frame is eligible, every selected source completed an applicable traversal, and zero candidate reports were retained at publication. A callsign-filtered scan cannot enumerate all Type 3 hash expansions. |
| Awaiting retrieval, pending, partial, unavailable, or fetch failure | At least one applicable window needs collection or refresh. Inspect **Retrieval coverage** for the attempt, last success, and scope. |
| Pending reconciliation | Evidence has changed. The worker has yet to publish a replacement decision. |
| Incomplete frame evidence or not applicable | The completed record lacks an eligible WSPR identity, slot, or band, or it used another mode. |

The two-minute cycle uses the planned time for each individual frame. For example, a WSPR-2 frame planned at 00:06:01 UTC belongs to the 00:06:00 report cycle. wspr.live uses dated mode code 1 from January 17, 2023 UTC. For WD10, Insights recognizes code 2 as WSPR-2 from March 1, 2026 UTC. Insights preserves the receiver’s spelling, including a cached expansion of a Type 3 call, and checks the encoder identity at the precision carried on air.

Ordinary source counts use the wspr.live spot ID. WD10 retains the original decode, its copy count, and its membership in each successful capture. The matcher groups WD10 evidence locally by transmitter, slot, meter band, reporting callsign, receiver designator, and code. Conflicting payloads in one group withhold confirmed attribution. An independently documented replica identifies one physical reception across feeds. Unknown overlap, a disputed revision, or conflicting assignments on verified replicas withhold the combined distinct-match total. Inspect each source separately. Additional receiving stations can increase reception counts while the number of completed transmissions stays constant.

## Compare what receivers heard

Select a WSPR completion in **Transmission timeline → Dated completions → View reports**. **Receiver reports** shows signed Hz relative to the planned center. A negative value means the reporter heard the signal low. Check **Retrieval coverage** for evidence about which searches ran. **Reporting callsign agreement for selected frame** counts distinct ordinary wspr.live reporting callsigns that heard the frame low, at center, or high. Each callsign contributes its median offset for that frame. **Other reports for this callsign and slot** lists reports with the same callsign, band, and cycle that lack support for the selected physical frame. The statistical panels require independently attributed ordinary reports and include observations outside the frequency screen.

Choose **Set baseline** beside the earlier completion. When the row reads **Baseline selected**, click the **UTC** of a later frame on the same executor and band. **Did the change help?** counts the reporting callsigns present for both frames. Closer means a smaller absolute offset. **Before and after by reporting callsign** shows each callsign’s contribution. A positive median shift means reports moved higher. A positive median improvement means reports moved closer to center. With no shared reporters or an incompatible frame selection the comparison has no result.

Set the Grafana time range to the operating period of interest. **Reporting callsign consistency in selected time range** shows each ordinary reporter’s observed frames and their signed distribution alongside the completed-frame count for that executor and band. The percentage at center uses the reporter’s observed frames. A missing report supplies no frequency measurement. Select **wspr.live** or **Both sources** to see these statistics.

## Inspect the evidence and receiver window

Published decisions include the matcher version, report digest, frame digest, planned cycle, signed residual in nanohertz, candidates before and after the frequency screen, reasons for exclusion, and collection gaps. Current results appear in `wsprry_history.match_current`. Database owners can compare earlier publications in `wsprry_history.match_run` by slot, band, and run ID. Replaying unchanged evidence reuses the current publication. Preserve the run history and referenced inputs when retaining results for later analysis.

The default ±5 Hz window is a software-fixture setting. Operational use requires independent, feed- and receiver-specific evidence for the band and date. Enter a qualified half-width in `wsprry_history.match_tolerance` with source, reporter, receiver, band, inclusive first cycle, exclusive end cycle, hertz, and the evidence reference. Use an empty receiver string for ordinary wspr.live reports. Overlapping qualifications withhold the assignment. The CLI’s `--tolerance-hz` changes the fallback for that invocation. Independently attributable out-of-window reports remain inspectable through `independent_key` and `support`.

An unpositioned coverage loss can block attribution across cycles. If independent evidence encloses a specific incident, the database owner can record its executor, witness, inclusive first cycle, exclusive end cycle, and evidence reference in `match_gap_bounds`. A later loss needs its own enclosure. Repeated sticky health indications have uncertain extent and cannot receive an individual bound. The views describe reported reception and collection coverage. An empty result does not establish a transmitter or receiver failure.

## Cross-check one frame

Use the same read-only data source for all three dashboards. On Reception, select the call, band, enabled source, and closed UTC cycle and record the applicable scan and last success. Follow **Mode** on the Transmission row. In Combined, copy the full physical key and select the same source under **Reports**. Compare the offline station-only report with the selected frame's key, terminal digest, source report IDs, revisions, candidate keys, and reasons. For an ambiguous decode, locate its report key in **Unassigned station reports** and scroll across to **Candidate evidence** and **Coverage gaps** to inspect the competing keys or the blocking witness. Record the run ID and matcher from `match_current`. A pending publication calls for an offline reconciliation. Missing retrieval calls for a check of the provider's scan history.

To evaluate a receiver window, write down the applicable receiver configuration, UTC bounds, reporting precision, uncertainty, and the rule for choosing and rejecting a half-width before inspecting validation residuals. Select frames by independently supported identity, cycle, band, mode, and power. Include attributable outliers on both sides of zero. Record why disputed or ambiguous observations were excluded. Split selection and validation by independent observations, and evaluate the held-out sample using the frozen width. Record both sample sizes and signed residual ranges. Enter a profile only for the qualified configuration and period. Reconcile and recheck the candidate reasons, including competing frames and observations outside the window. A run with zero candidate reports supplies no residual for this measurement.
