# Collect and view reception history

Use the reception dashboard to see which UTC cycles and paths produced reports for an enrolled callsign. It works with an empty local frame history. A report establishes that a receiving station reported a decode. Reception counts supply no denominator for attempted transmissions or decode success.

## Station reception map

Open **Station reception map** and choose the station, band, and UTC range. **Entire timespan** includes retained ordinary wspr.live reports even when station completions are missing. Choose a dated **Frame** to restrict the map and report table to that completion’s callsign, band, and two-minute slot. The report table shows which observations have independent frame attribution and includes frequency outliers.

Blue markers locate reporting callsigns and orange markers locate transmitting grids. One reporting callsign can represent several physical receivers, and several callsigns can share a grid. Click a blue marker and choose **View reports from** the callsign of interest. Use the **Reporting callsign** selector or **Reporting callsign paths** table when markers overlap. The map draws a great-circle arc for one unambiguous pair of endpoints. Distance and initial bearing are approximate and use Maidenhead grid centers. Choose **All reporting callsigns** to clear the filter.

**Report coverage · wspr.live** counts distinct spot IDs across the selected frame or timespan. A missing receiver locator or a disputed revision keeps a spot off the map and in **Individual reports · wspr.live**. That table shows source IDs, revisions, SNR, reported Hz, signed offset when supported, and attribution. The coverage totals remain visible while inspecting a single reporting callsign. They describe captured reports, without asserting receiver availability or full-band search coverage.

## Enroll callsigns and receivers

Use an Insights database initialized with `python -m wsprry_history init`. This command also upgrades an existing database. Run the following kind of enrollment as its administrator. The example uses invented identities for January 1, 2025 UTC on band code 14 (20 m). Replace them with authorized identities, periods, bands, and evidence before collection. Bounds are Unix seconds on even UTC minutes, inclusive at the start and exclusive at the end.

```sql
INSERT INTO wsprry_history.call_period
    (callsign, reported_as, band, valid_from, valid_until)
VALUES ('K1ABC', 'K1ABC', 14, 1735689600, 1735776000),
       ('K1ABC', 'PJ4/K1ABC', 14, 1735689600, 1735776000);

INSERT INTO wsprry_history.receiver_period
    (site, receiver, device, band, valid_from, valid_until, evidence)
VALUES ('W1RX', 'RX1', 'receiver-A', 14, 1735689600, 1735776000,
        'Synthetic inventory record 17');
```

Enter one row per approved reported spelling and band. A resolved bracketed callsign can have its own spelling. A generic hash, an unresolved compound identity, or an alias assigned to multiple callsigns during the same interval cannot establish station attribution. The existing [single-slot command](run-one-slot.md) can retrieve bounded co-channel candidates for matching. Its raw slot snapshot can include unrelated reports. The historical views require a dated, unambiguous callsign association.

WD10 collects all receiver designators for the requested transmitter spelling. Enter a dated receiver assignment when the receiving operator or project can identify the physical device. Close the old interval when a device is replaced. A designator can appear in the station dashboard before anyone has identified its device or clock.

Reference evidence is optional. Store the physical reference chain and connection, verification record, uncertainty, lock or holdover evidence, and review/expiry time in an operator evidence record. To associate that evidence with an interval, use `receiver_reference` with the device, shared reference ID, UTC bounds, state, lock state, uncertainty in Hz, and evidence pointer. The database accepts `candidate`, `verified`, `suspect`, or `expired`. A verified interval requires one applicable record, an uncertainty, and `locked` or `qualified_holdover` to appear verified. Overlapping or missing records yield `unavailable`. Devices using one reference share its ID. A reference label describes supplied evidence and cannot qualify frequency advice by itself.

## Poll and backfill

The ordinary wspr.live service documents a 20 requests/minute ceiling, personal/noncommercial use, and freely accessible results. Confirm the intended distribution before enabling ordinary polling. WD10 has its own collection terms and an explicit callsign option described below. [wspr.live conditions and query guide](https://wspr.live/)

Use standard PostgreSQL connection settings from [Run one slot](run-one-slot.md). Start the foreground worker on the approved collector host. To request historical work, queue a range for the same database. The worker processes it alongside current collection.

```sh
python -m wsprry_history backfill --from 2025-01-01T00:00:00Z --until 2025-01-02T00:00:00Z
python -m wsprry_history poll
```

Each ordinary backfill accepts up to seven days. Reissuing it requests a fresh traversal. `poll --once` schedules eligible ordinary windows and tries one work item per lane, then exits. Check coverage to see what remains. The ordinary worker schedules the last closed two-minute slot and a rolling 24-hour reconciliation range on each even UTC minute. It revisits eligible recent windows after an hour as capacity permits. Reconciliation starts at the beginning of each window so it can find rows inserted behind an earlier cursor. Catch-up speed depends on the number of bands, requests, and available source capacity. Reports that arrive outside the horizon need an explicit backfill.

| Source | Query scope | Shared request budget per Insights database |
| --- | --- | --- |
| `live` · wspr.live `wspr.rx` | Closed UTC slot, band, and enrolled reported spellings | 12 requests per rolling minute across polling, reconciliation, backfill, and the on-demand command |
| WD10 · `wsprdaemon.spots` | One enrolled transmitter spelling, all bands and receivers, up to one hour of closed slots | One request per ten minutes across workers, retries, and backfills on the installation’s database |

For ordinary collection, overlapping enrollments share one query per source, lane, band, and slot. Scheduled traversals allow four pages of 500 rows with one lookahead row per page, 2 MiB of response data in total, and a 24-second traversal budget. Duplicate cursor keys, truncation, malformed data, budget exhaustion, and outages prevent successful publication. The worker respects provider backoff and permits four non-deferred attempts per pending traversal. Across those attempts, the upper bounds are 16 page requests, 8 MiB of accepted response bodies, and four 24-second traversal budgets. Pure rate deferrals preserve the retry allowance. A dense interval that remains partial needs a reviewed retrieval change or a later explicit retry. Keep all clients using the same provider allowance on the same collector database and account for other users of a shared public IP.

### Collect WD10 receiver decodes

Run `python -m wsprry_history poll --wd10 AA0NT` to enable collection for the enrolled transmitter spelling. This also runs ordinary polling. The packaged poll service defaults to ordinary collection. To opt in under systemd, override its `ExecStart` with the installed poll command plus `--wd10 AA0NT`. Use one database for all workers in the installation. Requests go to [WD10](http://wd10.wsprdaemon.org) by HTTP GET.

The worker queues eligible slots in the past day, waits ten minutes after slot closure to allow uploads, and searches consecutive missing slots together. Queued gaps survive restarts. A successful empty slot is cached. An error preserves the previous successful capture and remains queued for paced retry. After an interruption longer than a day, queue any missing older interval explicitly. For uploads arriving after a successful search, use a narrow repair for the affected slots. Add `--once` to a WD10 backfill or repair to attempt one paced fetch inside that exact range without starting the ordinary poller. Inspect **WD10 search coverage** to see which slots completed.

```sh
python -m wsprry_history backfill --wd10 AA0NT --from 2026-12-01T20:00:00Z --until 2026-12-01T20:10:00Z
python -m wsprry_history backfill --wd10 AA0NT --repair --from 2026-12-01T20:00:00Z --until 2026-12-01T20:02:00Z
```

In **Station reception map**, select the frame and inspect **WD10 receiver decodes** and **WD10 reception counts**. Choose a reporting callsign to inspect its receiver designators and frequency spread. Filter the receiver designator column to inspect one receiver. The ordinary report table and coverage count show wspr.live spots separately. **WD10 search coverage** shows the actual search time and all-band row count, including successful empty slots. A repeated identical row has a copy count. A changed payload remains available in the archived capture. Each direct report credits WsprDaemon and its receiving station. A decimal frequency field alone cannot establish a receiver’s resolution, accuracy, or clock reference.

## Connect Grafana

Configure a PostgreSQL data source in Grafana using a dedicated login with database connection permission. Grant it access to the read-only views as the Insights database owner. Substitute the name of your existing viewer role.

```sql
GRANT USAGE ON SCHEMA wsprry_history TO history_viewer;
GRANT SELECT ON wsprry_history.reception_filters, wsprry_history.reception_detail,
    wsprry_history.reception_coverage, wsprry_history.reception_overlap,
    wsprry_history.wd10_coverage, wsprry_history.wd10_decodes TO history_viewer;
```

Import the dashboard JSON, select the Insights database, and choose a callsign, band, UTC date range, reception source, and reporter. The bundled country map uses local Grafana assets. [Download the Grafana dashboard](https://github.com/WsprryPi/Wsprry-Insights/blob/main/grafana/reception.json)

- **Reception by band and UTC hour** counts distinct reporting callsigns, eligible report rows, and distinct two-minute cycles per band. A site can report through several receivers. The heat map shows how many received cycles support each hour/band cell in the selected dates.
- **Receiver locations, distance, and paths** use four- or six-character Maidenhead grid centers. The paths table includes both original locators, maximum great-circle distance in km, and initial short-path bearing clockwise from true north. An unknown locator omits the geometry. A coincident or antipodal pair has no unique bearing.
- **Receiver SNR** shows mean reported dB per UTC cycle for a callsign, band, reporting site, locator, and dated device where known. Changing the source or receiver changes the population.
- **Source overlap** shows both sources for the selected stations, reporters, and bands. A combined count appears only when every candidate in the selection is resolved. A documented link between exact revisions counts the pair once. Matching callsigns, numeric IDs, or rounded frequencies alone leave overlapping reports unresolved.
- **Collection coverage and exceptions** cover both providers and all reporters in the selected callsign/band windows. A scan is one lane and scope. Counts cover recorded scans only. Restrict the date range to inspect a gap inside a longer selection. A complete zero-row scan records positive traversal of the authorized query as observed then. Pending, running, partial, deferred, unavailable, error, and absent scans each leave a gap. A last success older than two hours displays as stale, including for historical windows. A slot-command snapshot carries its own provenance. Use the coverage query below for the exact timestamps, last successful row count, provider backoff, and failure reason.

```sql
SELECT event_time, source, band, lane, state, attempted_at, last_success,
       row_count, freshness, provider_resume_at, detail
FROM wsprry_history.reception_coverage
WHERE callsign = 'K1ABC' AND band = 14
  AND event_time >= '2025-01-01 UTC' AND event_time < '2025-01-02 UTC'
ORDER BY event_time DESC, source, lane;
```

A failed refresh preserves the prior evidence. Identical retries deduplicate, differing bodies under one source identity remain disputed, and absence on replay does not delete history. The dashboard uses undisputed WSPR-2 observations. Inspect `reception_detail` for the original retained fields, parser, disputed flag, and mode classification. Ordinary code 1 is usable from January 17, 2023 UTC under the documented convention. Earlier ordinary records remain ambiguous. The WD10 parser interprets source code 2 as WSPR-2 from March 1, 2026 UTC. Earlier WD10 modes remain unclassified. Integer Hz and direct fractional MHz have separate representations. Raw metric, drift, receiver noise methods, and time offset retain their source meanings. Unknown spread units and unavailable reference evidence stay unknown.

Insights retains distinct reception revisions, enrollment evidence, and checkpoints. It has no automatic purge. The initial planning horizon is one year with a separate backup and recovery budget. Changing retention requires preserving evidence behind retained decisions and identifying expired coverage. [Capacity measurements and deployment gates](https://github.com/WsprryPi/Wsprry-Insights/blob/main/engineering/development/slice-b-reception.md)

## Check an unattended collection window

Before starting the supervised poller, inspect the database named in the unit and its drop-ins with `systemctl cat`. As the database owner, review all rows in `call_period` and `receiver_period`, and inspect `rx_scan` by source, slot, band, scope, lane, state, and retry time. A backfill job can be eligible outside the recent horizon. Include calls from other clients on the same public IP when budgeting requests. For an ordinary-only run, omit the `--wd10` option. Set a stop time for requests separately from the last eligible data cycle. Confirm the service stops at cutoff even across reboot. Retain evidence for the full interval if you need to verify zero direct traffic. Request-budget tickets expire and each scan's request counter describes its latest traversal.

To find an enrolled cycle with no scan, run the following as the database owner. Replace the example bounds, callsign, band, and enabled source. Each row represents one expected closed cycle and a scheduled lane that covered it. A missing lane value means the worker has no applicable scheduled scan for that cycle. A separate slot-command snapshot can still cover the cycle for an offline report.

```sql
WITH expected AS (
  SELECT DISTINCT c.callsign, c.band, to_timestamp(s) AS cycle
  FROM wsprry_history.call_period c
  CROSS JOIN LATERAL generate_series(greatest(c.valid_from, 1735689600),
      least(c.valid_until, 1735690200) - 120, 120) s
  WHERE c.callsign = 'K1ABC' AND c.band = 14
)
SELECT e.cycle, r.scan_id, r.scope, r.lane, coalesce(r.state, 'absent') AS state,
       r.attempted_at, r.last_success, r.row_count, r.provider_resume_at, r.detail
FROM expected e LEFT JOIN wsprry_history.reception_coverage r
  ON (r.callsign, r.band, r.event_time) = (e.callsign, e.band, e.cycle)
 AND r.source = 'live' AND r.scan_id IS NOT NULL
ORDER BY e.cycle, r.lane;
```

For a delayed decode, check the reported spelling and dated enrollment first. Compare the live traversal with the recent revisit. A failed or deferred revisit can retain an earlier success. Record both timestamps and the exact scope. Once a row arrives, follow the cycle to its [match publication](combined.md#inspect-the-evidence-and-receiver-window). Offline reconciliation cannot retrieve a late spot from the provider.

If scans fall behind while the poller is active, inspect its current query and wait event in `pg_stat_activity` on the selected database. On the small emulated pilot, PostgreSQL estimated enough work in the coverage view to compile 82 JIT functions. The query timed out after 50 seconds. The database owner refreshed statistics on the underlying pilot tables with the following command. PostgreSQL then ran the coverage query in 12.6 ms with its original JIT setting. Check the plan on your own data and verify the next two closed cycles and the recent lane after servicing the database.

```sql
ANALYZE wsprry_history.observation_notice, wsprry_history.receipt,
    wsprry_history.pico_grant, wsprry_history.match_source_loss,
    wsprry_history.spot_revision, wsprry_history.extended_revision,
    wsprry_history.call_period, wsprry_history.receiver_period,
    wsprry_history.reception_replica;
```
