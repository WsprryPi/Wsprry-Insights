# Phase 3 native Pi field trial

## November 30, 2026

Part A exercised the closed-system station. Part B will use later on-air transmissions to qualify a receiver-specific tolerance. The [Phase 2 record](phase-2-first-station.md#acceptance-results) supplies the original 20:38 UTC frame, its independent terminal digest, the 1,045-row ordinary slot snapshot, and two identical-file replays. The installed Pi and station archive predate rolling retention.

### Trial boundary

| Component | Field configuration |
| --- | --- |
| Transmitter | `wspr5`, Raspberry Pi 5, arm64 Trixie. Native GPIO4, 2 mA, terminated and attenuated closed path to the local receiver, AA0NT, Type 1 WSPR, band 14 (20 m). The owner authorized bounded RF activity. Scheduling and the saved transmit preference stayed off. |
| Pi software | Executable SHA-256 `ff85a45f99c399cdf4e3e632ad2db284fc5c714ac090cff3b07735e4fbd363ea`, WsprryPi `2c9e4a9c`, Setup installer `62027619`. Both revisions' station manifests specify Insights `b960d959cf0e74889f3386e115f7c133cdc29cd4` and archive SHA-256 `0b4591842c3c4e29e8c308302a330d0d160ba063cb4f732db91cdf3005a57352`, matching the Phase 2 installed artifact. |
| Collector | Private Phase 2 Ubuntu arm64 VM, installed collector `816663c74b191a41235404d36fc4ae7a24e24f53`, database `wsprry_phase2`, schema 6, enrolled Pi `e045…deb9`. At preflight the database held one enabled station, zero receiver or callsign enrollments, zero scheduled scans, and 106 deliveries. |
| Viewer | Grafana 12.3.0, loopback-only, expiring login with the installed viewer grants. The installed reception, transmission, and combined JSON matched the repository files byte for byte. SHA-256 prefixes were `573b720f`, `253d1ec9`, and `580504a1`. |
| Workload | One ordinary AA0NT spelling, band 14, the Phase 2 20:38 UTC slot and the interval 23:30–00:10 UTC. The owner approved private station viewing and free public trial results. A separate pilot poll service used the installed worker, restricted polling role, an absolute start guard, and a stop timer at 00:09:30 UTC. The original fixture poller was disabled. |
| Limits | Operator stop authority throughout. Ingestion restart guard at eight minutes on the first outage and six minutes on the separate repeat. Minimum free space 2 GiB, queue growth ceiling 16 MiB. The sizing objectives selected for the rehearsal were a 24-hour recovery point and one hour through restore verification. Private backup destination on the physically separate Pi. Restore on a new PostgreSQL 17 instance with networking disabled. |

The ordinary provider documents a UInt64 spot ID, UTC time, integer receive frequency in Hz, band 14 for 20 m, and code 1 for contemporary WSPR-2. The retained sample contained 1,045 distinct IDs in the 20:38 UTC cycle, integers from 14,096,552 to 14,097,246 Hz, and mode codes 1 and 3. Only code 1 was eligible as WSPR-2. The provider documents 20 requests per minute. The collector reserved at most 12 across all its ordinary lanes, leaving eight for other clients on the public IP. Traffic from other clients was unmeasured. Spot identity and frequency resolution alone cannot establish the physical receiving configuration. The direct service documents a separate per-receiver table. The pilot had no dated direct roster or approved recurring direct workload. Direct SigMonD was deferred. [wspr.live fields and usage conditions](https://wspr.live/) · [WSPRdaemon field definitions](https://www.wsprdaemon.org/fields)

### Outage and rotation

During the first interruption six records accumulated before reconnection at 23:30:33 UTC. All six IDs and digests subsequently matched central delivery with zero conflicts. The 23:30 closed-path frame finished after ingestion resumed. The separate repeat began with an empty queue at 23:32:27 UTC, and the 23:34 frame completed during the outage. The consistent read-only inventory immediately before reconnect at 23:36:04 contained 13 records, including the native terminal. The inventory contained 7,322 payload bytes, and the queue file grew from 57,344 to 69,632 bytes. Free space exceeded 374 GiB. Each original Pi, ID, and wire digest matched central acceptance. The last central timestamp was 23:36:31.258135 UTC. A subsequent read found all inventoried IDs gone. There were zero conflicting IDs or loss records in that inventory. The terminal position joined to exactly one native completion with digest `72c1a2063197f9ea7d3278141e500d53b827bb7b4a596d1ff99bddf9735452bc`.

Scoped, verified transfer installed replacement key `8574…`. The first durable acceptance under the new key and retirement of `9c32…` both occurred at 23:36:28.778329 UTC. Thirteen delivery rows bore the replacement key when checked. The station confirmed the replacement only after these checks.

### Dashboards and matching

The real reception dashboard and timeline used the same pilot viewer connection as the combined dashboard. Clicking **Mode** on the 20:38 native frame opened the matching physical key (`fa024c6b…` dashboard frame ID). With ordinary reports selected, publication 2, matcher `wspr-2/1`, displayed **No reports collected**, one completion, zero distinct matches, and zero supporting receiver rows. Coverage included both the closed-slot snapshot and recent scan 1. The latter attempted at 23:31:35 UTC, succeeded at 23:31:39 UTC, and returned zero AA0NT rows. This is a completed search for the enrolled Type 1 identity.

Four separate synthetic databases exercised the same installed dashboard in Chrome with read-only viewer access. One report matched one physical frame. Introducing a second independently eligible frame produced ambiguity. A failed mock refresh showed `fetch_failed`, the failed attempt, the previous success, and the retrieval error. A successful empty retrieval showed **No reports collected**. The hardware-free matching suite also checked out-of-window support, overlapping profiles, and disputed revisions. A real scoped receiver tolerance requires the independent on-air sample and held-out observations in Part B.

### Off-host recovery

A PostgreSQL repeatable-read transaction exported the snapshot for a custom-format dump. Sorted row-digest comparisons covered 48 tables and views, including authority, conflicts, evidence, scan scopes, and publication history. The dump excluded fence contents. The source and the retrieved copy on the separate Pi matched SHA-256 `7a3755e9a0fecb0a94941114a30da6d46c84443b73055619f4e29f232c6aa3c1`. The 284,988-byte transfer started and finished in the same recorded UTC second. That resolution is insufficient for a throughput estimate.

The isolated copy reproduced all 48 comparisons, including 133 deliveries, six physical completions, 1,045 spot revisions, two scans, and five stored match runs. All current publications were pending at this recovery point. The fence was empty before the hold. After `restore-hold` there were zero fence rows, enabled stations, unretired keys, or unsuspended grants. The pilot had no Pico grants. The independent pre-snapshot station receipt reconciled with zero missing accepted IDs. Restore through independent comparison, hold, and receipt verification took two seconds on the isolated host, excluding cluster provisioning and service reactivation. The database remained isolated.

The second recovery point was 23:49:27.229202 UTC (PostgreSQL visibility snapshot `1062:1062:`). The 295,822-byte off-host archive matched SHA-256 `58fdc8d4352dc3fcd9acde28837ddb837417fed929b5c6c098cbefb2641983f8`. Transfer took 0.42 seconds. A second empty, network-isolated PostgreSQL instance reproduced all 48 comparisons, including 160 deliveries, seven physical completions, 1,045 spot revisions, 28 scans, and 13 current publications. The external in-snapshot receipt reconciled with zero missing IDs, and the four hold checks passed. Restore through verification took about one second. The two verified transfers finished about 11 minutes 35 seconds apart, within the 24-hour recovery-point target. Both measured restores were within the one-hour verification target. Isolated host provisioning and production service reactivation remain outside those timings.

### Unattended restart

The collector boot ID changed from `55c01126…` to `ce2e360c…`. The pilot ingest service and bounded polling service both started at boot. The Pi then changed boot ID from `f7e46bab…` to `80f432fb…`. The backend, reader, and forwarder started without manual service activation. The native producer was ready with zero active frames on either side of reboot. Its stream changed from `1741…/427c…` to `05b3…/a85a…`, at sequence zero in each scope. The SQLite checkpoint matched the live producer each time. The Pico checkpoint stayed separate. These trial-era native process streams do not expose rolling-store ordinals. A reset records a boundary with unknown intervening transmission coverage. A UTC interval for a missing provider scan cannot bound that native loss.

The first post-boot single-frame preflight exited before recording an RF attempt. After the station reported UTC synchronization and idle GPIO4, one bounded run completed in 110.700091 seconds. Its 23:46 UTC frame was accepted at 23:47:54.138227 UTC, appeared once under terminal digest `2bef976603fd575e35e9fa5103379430416c9c8253fd708bd106b3adaf4505b3`, and appeared in publication 39 with matcher `wspr-2/1`. Live scan 57 succeeded at 23:48:09 UTC and recent scan 69 at 23:48:15 UTC, both with zero AA0NT reports. The backend and forwarding workers were active afterward and the GPIO4 output was off.

The first saved post-backup receipt checked on the isolated copy contained five IDs. All five were missing and had been accepted on the live collector after the recovery point. A single saved acknowledgment covers only its own accepted batch. No claim is made for intervening batches without independent receipts.

### Scheduler delay and software verification

Early in the trial the poller spent minutes reconciling a small number of windows. A read-only measurement of its coverage query on the pilot timed out after 50 seconds. PostgreSQL planned 82 JIT functions. With JIT disabled in a diagnostic transaction, the query took 7.4 ms. Refreshing statistics on the small pilot tables removed JIT from the plan with the original settings and brought execution to 12.6 ms. The supervised worker continued running. After boot, both the live and recent lanes completed the 23:40 UTC cycle (scan IDs 3 and 17). The live lane completed the following 23:42 UTC cycle (ID 19). Each traversal returned zero reports. The initial scheduled gaps and native stream resets are separate evidence.

The physical-key and station-only CLI comparison reproduced publication 2's terminal digest and zero supporting reports. The new expected-cycle handbook query returned five absent cycles in the fixture, then one pending and four absent after scheduling one cycle. The documented read-only inventory ran under the installed forwarder account. Verification passed all 95 collector tests with disposable PostgreSQL, all 59 pinned encoder checks, and the strict Python 3.11 handbook build.

The polling service was active from 23:31 UTC and stopped by 23:49:05 UTC, before its authorized cutoff. All 14 ordinary scans completed with one page and zero enrolled reports each. All 14 direct scans were unavailable with an empty roster, zero attempts, and zero requests. Neither source recorded a rate deferral or provider backoff. The five absent live-lane cycles had no live-lane last success. The recent lane subsequently retrieved each one. Every enrolled cycle that had closed during observation had applicable ordinary coverage by shutdown. The enrollment continued to 00:10 UTC. Cycles beginning at 23:48 UTC and later were outside the observed closed cycles and have no trial coverage claim.

| Cycle UTC | Live scan ID · attempt / last success UTC | Recent scan ID · attempt / last success UTC |
| --- | --- | --- |
| 20:38 | Outside current lane | 1 · 23:31:35 / 23:31:39 |
| 23:30 | Absent | 5 · 23:45:32 / 23:45:36 |
| 23:32 | Absent | 15 · 23:45:23 / 23:45:27 |
| 23:34 | Absent | 9 · 23:45:14 / 23:45:17 |
| 23:36 | Absent | 7 · 23:45:05 / 23:45:08 |
| 23:38 | Absent | 13 · 23:44:56 / 23:44:59 |
| 23:40 | 3 · 23:42:18 / 23:42:24 | 17 · 23:42:25 / 23:42:31 |
| 23:42 | 19 · 23:44:42 / 23:44:46 | 27 · 23:44:46 / 23:44:50 |
| 23:44 | 37 · 23:46:02 / 23:46:05 | 49 · 23:46:05 / 23:46:09 |
| 23:46 | 57 · 23:48:04 / 23:48:09 | 69 · 23:48:10 / 23:48:15 |

### Operating targets

From 23:36:17 to 23:49:16 UTC (779 seconds), the database grew from 11,392,691 to 11,613,875 bytes. Deliveries rose from 120 to 160, scheduled scan rows from two to 28, and stored match runs from five to 39. Over the same interval the delivery relation including indexes grew by 16,384 bytes and the publication relation by 147,456 bytes. This sample included a reboot, backlog replay, and quiet reception windows. Its growth of about 0.98 MiB/hour projects to 0.69 GiB in 30 days or 8.3 GiB in a year. The VM had about 6.1 GiB free at preflight. Annual retention at that rate would exceed its free disk before accounting for WAL or maintenance.

For this pilot, budget 1 GiB of primary growth for the next 30 days and remeasure after a representative day with real reports. Reserve WAL and maintenance space separately and monitor free disk. Keep space on the restore host for a full database and its incoming archive. For a 24-hour recovery point objective, target two verified off-host copies per day, allowing one missed 12-hour transfer before the objective is reached. For seven days of copies, size the backup store for 14 dumps at the projected size and review actual compressed sizes. These are operating targets. The bounded trial exercised two copies and did not deploy recurring backup jobs.

The repeat interruption lasted 217 seconds. The physical queue peaked at 69,632 bytes and the inventoried backlog drained in about 27 seconds to the last central acceptance (about 0.49 records/second). At that peak, the ordinary queue budget left more than 447 MiB, and disk headroom above the 2 GiB reserve was much larger. One short burst and SQLite page allocation give insufficient evidence to extrapolate a sustained hourly fill rate. The demonstrated outage tolerance is 217 seconds under this workload. The seven-day age limit still applies to the oldest record.

### Handoff

Part A met the closed-system field criteria. The pilot ingest service, native producer, reader, and forwarder returned to service with forwarding enabled, the pilot queue drained, and RF output off. Live polling ended early within the approved window. The temporary poll units and Grafana login were removed. The original poller was disabled and inactive. Final station readback found zero pending records. The station retained the confirmed replacement credential. Both rehearsal databases remained fenced and isolated.

Part B is open by operator decision. For the next on-air run, retain the UTC interval, station settings, and physical completions. Insights can align eligible provider observations for each frame and select independent training and validation observations under the [receiver qualification procedure](../plans/phase-3b-on-air-receiver-matching.md). The closed pilot supports no receiver-specific operational half-width.

## December 1, 2026 — First on-air Phase 3B frame

The locally built ARM64 WsprryPi executable on wspr5 used base revision `c9487656` with the Type 1 locator and ordinary RP1 WSPR changes. Installed SHA-256 was `93ff84ad4e176dbc679a64a188658484a740ceb69f7609da8b83303ad55ea2e1`. The operator described the antenna path as a TIS-1A amplifier, a 20 m low-pass filter, and a 160 m OCFHW antenna. The single-frame native run used GPIO4 at 2 mA, zero frequency offset, and the 17:22 UTC cycle. With station locator `EM18ig`, the Type 1 message identified AA0NT, EM18, and 30 dBm advertised power. The station logged a 14.097100 MHz center, a 17:22:01 UTC start, and completion at 17:23:51 UTC after 110.691023 seconds. The one-shot exited successfully. GPIO4 returned to input, saved Transmit was off, and the managed producer, reader, and forwarder returned to service. The collector poller stayed disabled and inactive.

The pilot database accepted the first two native positions for the cycle. The terminal at position suffix `0000000000000003` remained in the station forwarding queue after the collector returned HTTP 400. The original terminal recorded complete source and normalized outcomes and confirmed cleanup. The installed pilot collector's record validator rejected that terminal. An isolated run of the Insights `902e93f` validator accepted the same record. Durable terminal delivery, reception evidence, and receiver qualification remain open pending collector compatibility and separate reception work.

### Collector upgrade and terminal delivery

On December 1 the pilot ingestion service moved from Insights `816663c` to `902e93f`, and `wsprry_phase2` migrated from schema 6 to 7 after a private database backup. The earlier HTTP 400 came from the old native terminal envelope: its closed schema allowed `seq`, `kind`, and `terminal`, while the producer also supplied the required current-contract field `process_boot`. The upgraded runtime validated the original terminal before activation.

The station's next successful batch receipt covered 13 records and included the original terminal delivery ID and wire digest. The queue drained to zero. PostgreSQL recorded acceptance at 17:48:35.370465 UTC. A repeatable-read check found one native delivery at the expected ID and position, one matching evidence origin, one evidence row for the physical key, one completed native 20 m frame in the 17:22 UTC cycle, and zero conflicting deliveries for the ID. The stored message was AA0NT EM18 30 with confirmed cleanup and terminal SHA-256 `c325af3a3010e39456a36a84693e252a37d18781f5de83c679848f0c43763f82`. The collector poller remained disabled and inactive, and wspr5 reported GPIO4 output off. Receiver qualification remains open.

### December 1, 2026 — Receiver reports for the 17:22 and 18:00 UTC frames

Both native wspr5 frames encoded Type 1 `AA0NT EM18 30` on 20 m with zero placement offset. The pilot database `wsprry_phase2` recorded both completions with confirmed cleanup and a nominal center of 14,097,100 Hz. For each cycle, one ordinary wspr.live request selected AA0NT and band 14. The comparison used the completed frames in Insights `902e93f` and matcher `wspr-2/1`. All returned reports uniquely supported the corresponding frame before frequency screening. The signed offset below is the receiver-reported frequency minus the stored frame center.

| UTC cycle | RP1 correction source | Effective correction | Reports | Median reported Hz | Median offset | Inside fixture ±5 Hz | Outside |
|---|---|---:|---:|---:|---:|---:|---:|
| 17:22 | Host-clock estimate | −44.521 ppm | 39 | 14,097,068 | −32 Hz | 0 | 39 |
| 18:00 | Direct RP1 PPS on GPIO17 | −46.5165 ppm | 107 | 14,097,100 | 0 Hz | 72 | 35 |

Thirty reporter callsigns appeared in both lookups. Their median paired change was +32 Hz, which also accounts for the movement seen when comparing the two full sets of reports. At 18:00 the transmitter used a qualified direct PPS estimate of −0.2715 ppm in addition to the intrinsic −46.245 ppm, with zero residual trim. It started at 18:00:01 UTC and completed at 18:01:51 UTC. Its terminal SHA-256 was `2bcd1b893f393faa9fd0845d3e1aeb0a5b7f0f0e9329603971cf259f08841c19`. Direct PPS remained enabled. Saved Transmit was off, GPIO4 returned to input, and the collector poller remained disabled and inactive.

**Qualification remains open.** These two spot lookups document the effect of changing transmitter calibration. Each configuration contributed one physical cycle, and the offsets were examined for that comparison. The one-time comparisons did not freeze a receiver-specific spot revision inventory or produce a held-out validation group. No receiver profile was published.

To qualify one receiver, follow the [Phase 3B selection, validation, and publication procedure](../plans/phase-3b-on-air-receiver-matching.md). Use distinct cycles under one stable transmitter configuration. Document one reporter’s physical receive path, decoder, frequency convention, and precision across the proposed interval. Before inspecting offsets, freeze the eligible frame keys and spot revisions, exclusions, minimum cycle counts and time spans, chronological split, reporting increment, uncertainty allowance, and justified maximum half-width. Derive the width from the earlier group and test it once on the later group. After every eligible held-out observation passes, recheck the evidence and overlap, publish the dated profile, reconcile, and verify the held-out decisions and profile boundaries in the offline report and Grafana.

### December 1, 2026 — K9TRV-2 frame attribution and frozen split

The two bounded wspr.live lookups covered 18:18–20:18 and 20:36–21:36 UTC (exclusive ends) for AA0NT, K9TRV-2, 20 m, and WSPR-2. They returned 46 and 29 distinct spot IDs respectively, one per reported cycle. Across 90 scheduled slots, Insights recorded 89 completed frames with qualified direct PPS. The 19:02 slot stopped before RF. Fourteen completed cycles had no K9TRV-2 report in the retained snapshots. The operator accepted George’s documented receive configuration for this test. All 75 reports carried uploader version `WD_3.4.6-2`.

At 21:57 UTC a read-only snapshot of `wsprry_phase2` checked all executors for each reported cycle using matcher `wspr-2/1` frame reconstruction and encoded-payload validation. Each cycle had exactly one completed WSPR frame on the band. Its planned start, Type 1 AA0NT EM18 identity, and 30 dBm power agreed with the report scope and fields. Each physical key and terminal digest matched the original native delivery inventory. All recorded coverage gaps belonged to the same Pi as the supported frame. No competing executor blocked attribution.

| Frozen group | Distinct cycles | First UTC cycle | Last UTC cycle |
| --- | ---: | --- | --- |
| Selection | 38 | 18:18 | 19:58 |
| Held-out validation | 37 | 20:00 | 21:34 |

The private membership manifest binds each group to its spot ID, count-only fields, physical key, and terminal digest. Its SHA-256 is `ef1d1a35de4bc3b17b8fdb7e225659ee732ee97a217a078f6854c6c22c7362bf`. The split used UTC order before inspection of either group’s frequencies. The historical 17:22 and 18:00 comparison is outside both groups. The collector held zero full ordinary spot revisions for these 75 IDs at the check. Before measuring offsets, bind the full source revisions to the frozen IDs, verify that the attribution fields still agree, and record the width-selection criteria. Preserve any discrepancy against the frozen membership.

### December 1, 2026 — K9TRV-2 tolerance criteria frozen before measurement

These criteria apply to ordinary wspr.live reports from K9TRV-2 in the frozen 20 m split above. George described a GNSS-disciplined receive installation using a TAPR MVR GPSDO and 27 MHz external references for three RX888s. The operator accepted that installation for this interval. The profile applies to the reporter as observed across that installation. The ordinary reports do not identify an individual RX888.

| Decision | Frozen criterion and basis |
| --- | --- |
| Adequacy | Require at least 30 distinct physical cycles spanning at least 58 minutes from first to last planned start in **each** group. This gives each group the equivalent of an hour of two-minute WSPR opportunities and implements the 60-cycle target. Selection has 38 across 100 minutes. Validation has 37 across 94 minutes. This is an empirical check for this installation and interval. |
| Measurement | Use ordinary wspr.live reported frequency minus the accepted native frame center, in Hz, preserving sign. The ordinary source supplies whole Hz. Use a 1 Hz reporting increment and 0 Hz additional uncertainty allowance. Both selection and validation use the same reported quantity. No independently measured receiver error or decoder rounding correction is available to add. |
| Operational ceiling | Withdrawn before opening either group. The earlier host-clock discrepancy supplied no measured tolerance for K9TRV-2. |
| Chronological comparison | Summarize the first 38 signed offsets and freeze their observed range. Then open the later 37 once and count observations outside that range. Include every attributed report. This analysis describes the two stations over the observed interval. Production tolerance remains a separate decision. |

One shared-budget wspr.live request at 22:32:30 UTC captured the full ordinary source fields for the 75 frozen IDs. The query was restricted to the frozen cycles, band 14, WSPR-2, AA0NT, and K9TRV-2. All 75 IDs appeared exactly once and all frozen attribution fields agreed. The private revision manifest binds each canonical PostgreSQL-compatible source revision digest to its physical key, terminal digest, cycle, and frozen group. Manifest SHA-256: `dc583742deeca7e3abcbb7b8212e0578286a666e882cc7537b150936e5602bf1`. Raw response SHA-256: `734ca7a122105ff37a7d20b3908e95edf1f87ab1eb4a246a90afd9fd45fdda15`. The capture was retained privately without computing or displaying residuals.

### December 1, 2026 — K9TRV-2 signed offsets with direct PPS

Before opening the later group, the first 38 reports established a signed range of **0 through +3 Hz** relative to the 14,097,100 Hz frame center. Their median was 0 Hz. Of these, 36 reported the planned center, one was 1 Hz high, and one was 3 Hz high.

The later 37 reports also had a median of 0 Hz. Their signed range was −1 through +1 Hz. The 21:02 UTC report was 1 Hz low, the sole later observation outside the earlier signed range. Across both groups, 70 reports were exactly at center, three were 1 Hz high, one was 1 Hz low, and one was 3 Hz high (18:18 UTC). All 75 contribute to the result. The median gives no evidence for a local frequency adjustment on this 20 m path during the trial. This comparison establishes neither an absolute calibration nor a production matching tolerance.

### Standard dashboard workflow

On December 1, 2026, the operator replaced the earlier receiver-width publication criterion with station-history navigation, descriptive frequency feedback, and a paired comparison. The earlier tolerance discussion above records the historical trial. The resulting standard Grafana definitions use the selected executor, frames, band, source, and UTC range.

Verification used a private snapshot of the pilot station history, a read-only Grafana login, and offline reconciliation. The 39 and 107 ordinary observations came from the original attributed field extracts, including source IDs, receiver identities, received frequencies, grids, and SNR. They are identified as archived extracts. Their hashes describe the retained fields. The later 75 have complete, digest-verified ordinary revisions. The replay did not create successful full-band scan records. The two longer runs had one pre-RF cancellation and 89 completed frames. RF and provider polling remained off.

| Operator check | Observed result |
| --- | --- |
| Open the 17:22 completion and inspect each candidate | 39 individual reports, including all 39 outside the fixture screen. Of 39 distinct reporters, 37 heard it low and two high. Median −32 Hz. |
| Open the 18:00 completion | 107 individual reports. Of 107 distinct reporters, 53 heard it low, seven at center, and 47 high. Median 0 Hz. |
| Compare 17:22 with 18:00 using the same reporter callsigns | 30 pairs. Absolute offset decreased for 28 and increased for two. Median improvement was 31 Hz and median signed movement was +32 Hz. Reversing the frame order produced no comparison. |
| Select the two longer runs from 18:18 through 21:36 UTC | 89 completions. K9TRV-2 appeared in 75, with one low, 70 at center, and four high. Median 0 Hz, range −1 to +3 Hz. |

A browser walkthrough opened the station reception overview from the timeline callsign, followed **View reports** on the earlier completion, selected it as the baseline, and opened the later UTC row. Grafana rendered the paired result using the standard JSON definitions. Both frame detail row counts and the period statistics were independently checked through Grafana’s read-only datasource.

The comparison describes two transmissions sharing 30 reporters, and the longer series describes one reporter hearing 75 transmissions. Neither establishes absolute RF accuracy or a probability of reception. Phase 3B used no direct receiver feed and published no tolerance or numerical setting recommendation.

### Station reception map verification

The local Grafana home opens the packaged station map against the read-only pilot snapshot. The 17:20–21:36 UTC selection on December 1 contains 91 confirmed 20 m frames and 221 retained ordinary reports from 116 reporting callsigns. Selecting the 17:22 frame yields 39 distinct spot IDs, 39 reporting callsigns, 39 mapped reports and zero unmapped. All 39 IDs, callsigns, frequencies, and SNRs agreed with the archived field extract. All 39 retained independent attribution. The receiver drill-down for K9TRV-2 showed one report at −4 dB SNR and −33 Hz relative to the frame center. The map used one station origin for that frame. A hardware-free fixture separately exercises missing receiver locators and contradictory revisions. Verification used retained inputs with RF and polling off.

### Clock reference in the pilot recommendations dashboard

The [field comparison panel](phase-3b-clock-reference-panel.json) joins the two clock-source observations above to retained frames by UTC cycle and terminal digest. Effective correction and residual trim come from the matched frame evidence. The ordinary period summary recorded a new execution boot at the second period boundary. Both frames recorded the same correction mode and zero residual trim. The host-clock and direct PPS labels come from the December 1 field checks.

To reproduce the pilot view, append the panel to the local copy of the [recommendations dashboard](../../grafana/adjustments.json), set the first panel’s height to eight grid units, and select the wspr5 executor and a UTC range covering both frames. The comparison belongs to the pilot engineering record.
