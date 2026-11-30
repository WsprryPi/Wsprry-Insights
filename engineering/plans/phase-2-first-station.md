# Phase 2 implementation plan — Prove one native Pi and one UTC slot

Use one enrolled WsprryPi executor, one known native WSPR completion, one band, and one closed two-minute UTC slot. Deliver a **First station** quickstart and an engineering record showing what arrived through the forwarder, what wspr.live returned for the slot, and what happened when an independent capture of the same frame was imported twice. A successful pilot can have zero receiver reports. [Alpha roadmap](../../ROADMAP.md) · [Project contract](../../CONTRACT.md)

[Phase 2 implementation prompt](../prompts/phase-2-first-station.md)

## Pilot inputs and limits

Use `wspr5` as the native Pi station and a copy of the Phase 1 Ubuntu collector VM with a fresh pilot database. The selected Pi runs 64-bit Trixie. The pinned station package passed the [disposable Trixie VM checks](../development/station-destination.md#raspberry-pi-os-trixie-station-package-verification). Point the pilot ingestion service and all evidence queries at that database. Preserve the original guest and its fixture database.

- Use the [Phase 1 collector and target profiles](../development/phase-1-installers.md) and the [qualified station destination archive](../development/station-destination.md). Verify the station archive against its pinned SHA-256 before installation. Record artifact versions and digests, the Pi build, the host profiles, and the selected pilot database. If those deliverables are unavailable, prepare the evidence queries and exercise the walkthrough with existing fixtures. Keep the station trial open.
- Record the authorized collector, Pi, installation and enrollment actions, observation/export scope, and permitted use of the evidence. The operator authorized one ordinary wspr.live fetch for the selected frame’s band and two-minute UTC slot after that slot closes. Use the first normal native WSPR transmission that completes on `wspr5` after enrollment. Have the forwarder and independent reader ready for that frame. The operator reports that the standard signal path connects to the SDR on `wspr5`. Leave transmission timing to normal station operation. Plan capture around the observation-enabled backend’s lifetime because a service restart can discard retained native pages. A new transmission, if needed, belongs to the station owner’s separately authorized workflow. Station access, service deployment, provider access, and RF operation each require their own scope.
- Keep scheduled reception polling off for the pilot and use only the ordinary wspr.live feed. Preserve unrelated services and data on both hosts. The pilot requires no Pico commissioning, changes to the producer contract, new dashboards, matching-policy changes, or frequency qualification. Unattended operation and outage/recovery trials belong to Phase 3.

## Procedure

### 1. Install, enroll, and establish delivery

Start with a ready collector and a working native Pi that has never forwarded to Insights. Use a build containing the WsprryPi route repair tested at `e5460afe` and record the actual pilot build. [Setup verification on disposable VMs](../development/station-destination.md#wsprrypi-setup-verification) Open **Setup → Wsprry Insights**, select the pilot Pi, and choose **Read station status**. If station support is missing or too old, verify the installed version locally, install or upgrade the qualified station package, then return to Setup and read status again. An unavailable status alone does not establish that the package is missing. A fresh install defaults to forwarding off. Record the saved preference, active and pending origins, and last acknowledgment. Establish the owner-verified executor identity and an empty Pico allowlist. Preserve existing keys, grants, and the ingestion fence. [Install and control the station forwarder](../../docs/transmission.md#install-and-control-the-station-forwarder)

Review the collector HTTPS origin in Setup and confirm **Change collector enrollment** when enrollment is needed. Provision the verified trust and station-bound credential through the protected transfer procedure. Read back the active origin and enrollment in Setup, then review and confirm **Enable forwarding** if forwarding is off. Record the Setup readbacks. Local station commands can diagnose package or enrollment issues. [Enroll a station](../../docs/transmission.md#enroll-a-station) · [Installed command contract](../../docs/transmission.md#change-a-stations-collector)

Verify that WsprryPi’s running producer has observation enabled. If its startup option changed, defer any authorized restart until the transmitter is idle and protect any retained pages needed for capture. Record the station’s saved preference, worker state, upload permission, and the time and origin of its last durable acknowledgment. Confirm a fresh acceptance at the pilot collector against its database.

Record the first committed delivery for this pilot enrollment in the selected database. Capture the Pi, credential key ID, delivery ID, kind, and central receipt time from `wsprry_history.delivery`. A health or boundary record can establish first contact. For the frame proof, locate the accepted native event and join its Pi and publication position to `wsprry_history.transmission_origin` and its frame key to `wsprry_history.transmission_timeline`. Use a pilot database with known input history so earlier file imports cannot supply this frame. Save the joined row **before importing the capture**. Once the terminal is identified in step 2, bind the verified Pi and its full native publication position as psql variables for this read-only query. [Transmission schema and views](../../wsprry_history/transmission.sql)

```sql
SELECT d.id, d.received, d.position, t.frame_key, t.digest AS terminal_digest
FROM wsprry_history.delivery AS d
JOIN wsprry_history.transmission_origin AS o USING (pi, position)
JOIN wsprry_history.transmission_timeline AS t USING (frame_key)
WHERE d.pi = :'pi' AND d.position = :'position'
  AND d.lane = 'native' AND d.kind = 'event'
  AND t.family = 'pi' AND t.mode = 'wspr';
```

### 2. Identify the frame and secure the independent capture

Select the terminal for a locally executed, finite, native WSPR frame with confirmed completion and cleanup. Record its physical key `("pi", executor_id, producer_boot, run, frame)`, publication position, terminal evidence digest, planned UTC start, nominal frequency, and encoded payload. Derive the aligned two-minute slot from that frame’s planned start and use its supported numeric band. For a paired transmission, use the selected frame’s own start. Verify that the slot report contains an eligible frame with that key. [Frame projection](../../wsprry_history/storage.py) · [Read the report](../../docs/read-the-report.md)

Capture the full retained major-1 NDJSON export directly from the provisioned reader on `wspr5` while the selected terminal is retained. The operator authorized this export, including other retained slots and any available Pico pages, for private transfer to the pilot VM and both replay-check imports into its fresh database. Check the contents before transfer and import. [Run one slot](../../docs/run-one-slot.md)

Capture can precede central delivery. Keep the successfully completed file private and defer import until the forwarder baseline is recorded. Record its provenance and verify its SHA-256 across transfer. Locate the native terminal in its original page and match executor, stream, position, physical key, and terminal body to the forwarded evidence. Record any gaps that affect that comparison. If the target has expired or the observations conflict, retain the discrepancy. A reconstruction from a queue or database would reuse the forwarding path and cannot establish this independent read. [Collection coverage](../../docs/collection-coverage.md)

### 3. Retrieve the slot once and read the first report

On the collector, use the installed Python and libpq settings for the pilot database. Set `SLOT` to the selected even UTC minute and `BAND` to its wspr.live code. Run the two commands separately so a failed fetch still leaves a readable offline report.

```sh
python -m wsprry_history fetch --slot "$SLOT" --band "$BAND"
python -m wsprry_history report --slot "$SLOT" --band "$BAND" --sources live
```

Record the fetch exit status, attempt time, last successful retrieval, error if present, slot-command coverage, and target frame’s eligibility and status. After a successful fetch, use the slot-command timestamp and each spot’s snapshot membership (`in_slot_snapshot`) to identify results from the retrieved window. Identify receiver reports by spot ID, receiver, decision, and candidate frame keys. Preserve ambiguous candidates and reasons for withholding attribution. The query covers the whole band for that slot, so unrelated decodes may appear in the same report. Record the matcher, applied tolerance, and any fixture-only qualification label. Treat a software match as a candidate attribution under that screen. Leave field qualification to Phase 3.

| Observation | Interpretation for the quickstart |
| --- | --- |
| Fresh successful fetch, complete live coverage, eligible frame, and `no_collected_match` | The retrieved snapshot has zero candidate reports for this frame. Other transmitters may have reports in the same window. |
| Matched, ambiguous, or unassigned candidate reports | Show which IDs support the selected frame, which have competing candidates, and which remain unassigned. Report the retrieval status alongside those decisions. |
| `not_fetched`, failed fetch, or incomplete coverage | Reception remains unverified for this attempt. An older successful snapshot may still supply visible rows. Show its timestamp and the current error or coverage state. |

Keep the query within the slot command’s existing row, byte, and request limits. A capped response or provider refusal leaves the live retrieval criterion open. Ask the operator and obtain approval before any retry, including after a failed or incomplete attempt. Use offline reports for the rest of the pilot. If live access is unavailable, complete the independent replay checks and record reception as pending. [Fetch bounds](../../wsprry_history/feed.py) · [Report semantics](../../wsprry_history/association.py)

### 4. Import, replay, and compare

Use the same pilot database, enrolled `PI_ID`, and verified capture file. Take the baseline after forwarder delivery and before the first import. Compare the terminal digest from the timeline to the capture terminal using the collector’s canonicalization. The file SHA-256 covers the NDJSON bytes and the delivery digest covers the wire record. Keep these values distinct. For each pass, run the import to completion and then inspect the key-specific timeline row and offline slot report.

```sh
python -m wsprry_history ingest --pi "$PI_ID" "$CAPTURE"
python -m wsprry_history report --slot "$SLOT" --band "$BAND" --sources live
```

Repeat that pair once using identical file bytes. Record the result after forwarding alone, after the first import, and after replay. At each point the target key must occur exactly once with the same terminal digest and native publication binding. Count the selected key in the timeline itself and in the report’s `frames` array. Counting rows in a delivery or receiver join can multiply one occurrence. Check that the report still accounts for its candidate reports. Compare the selected key directly because other legitimate frames can share a slot. With unchanged inputs, candidate IDs and decisions should agree after replay. If new evidence changes those decisions, explain the change separately. If a contradiction withdraws the selected completion, the frame criterion remains open. File imports do not create station delivery receipts.

## Acceptance and handoff

| Deliverable | Evidence required to close Phase 2 |
| --- | --- |
| Enrolled station and forwarded completion | Setup status and enablement readbacks from the working Pi, reviewed collector origin, running producer observation, first durable delivery at that collector, and a pre-import native event bound to the selected physical frame. |
| One live slot report | Successful authorized fetch of the stated slot and band, with timestamped coverage, the target frame, and its candidate outcomes, whether matched, ambiguous, unassigned, or zero. A positive decode is optional. |
| Independent replay proof | Trusted capture provenance, matching target terminal, successful imports of identical bytes, and the keyed count and digest at all three checkpoints. |
| **First station** quickstart | Add the page to the [operator manual](../../docs/index.md). Link the installation and enrollment guides. Begin in Setup on the working Pi, cover the package prerequisite, and walk through destination review, protected enrollment, enablement, first central delivery, the first report, and both imports. Show both successful-zero and failed/incomplete retrieval using labeled fixture examples for outcomes the pilot did not exhibit. Check commands and displayed fields against the pilot and run the [strict handbook build](../../CONTRIBUTING.md#build-the-operator-manual). |

Keep redacted commands, versions, time bounds, before/after results, and remaining limitations in `engineering/development/`. Store raw captures, credentials, and private station details outside the repository. Use the existing [collector fixtures](../../tests/test_collector.py) to verify replay and stale-snapshot examples on a disposable database. If a collector defect prevents the pilot, document the failing case and follow [collector verification](../../CONTRIBUTING.md#verification) for a narrowly scoped correction. Close the milestone only when the station evidence supports each criterion. If a prerequisite, capture, or live result is missing, name the specific open criterion and retain the completed evidence. At the agreed end of the pilot, leave forwarding in the state authorized by the operator and preserve the queue and database.
