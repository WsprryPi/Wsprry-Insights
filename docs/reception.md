# Collect and view reception history

Use the reception dashboard to see which UTC cycles and paths produced reports for an enrolled callsign. It works with an empty local frame history. A report establishes that a receiving station reported a decode. Reception counts supply no denominator for attempted transmissions or decode success.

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

For direct WSPRdaemon collection, obtain dated SigMonD project or operator evidence linking the reporting site and receiver designator to a physical device. Close the old interval at replacement and start the new device at the same boundary. Preserve the inventory record with decoder, configuration, and precision changes. An empty roster yields an unavailable direct-source window. Multiple device assignments for the same designator make attribution ambiguous and exclude those reports from the analytical selection.

Reference evidence is optional. Store the physical reference chain and connection, verification record, uncertainty, lock or holdover evidence, and review/expiry time in an operator evidence record. To associate that evidence with an interval, use `receiver_reference` with the device, shared reference ID, UTC bounds, state, lock state, uncertainty in Hz, and evidence pointer. The database accepts `candidate`, `verified`, `suspect`, or `expired`. A verified interval requires one applicable record, an uncertainty, and `locked` or `qualified_holdover` to appear verified. Overlapping or missing records yield `unavailable`. Devices using one reference share its ID. A reference label describes supplied evidence and cannot qualify frequency advice by itself.

## Poll and backfill

Before any live use, confirm the current schema, permitted access, quota, actual roster, and intended distribution with each provider. The ordinary source documents a 20 requests/minute ceiling, personal/noncommercial use, and freely accessible results. Resolve use with a private dashboard before enabling it. The direct service needs its own approval and load agreement. [wspr.live conditions and query guide](https://wspr.live/) · [WSPRdaemon fields](https://www.wsprdaemon.org/fields)

Use standard PostgreSQL connection settings from [Run one slot](run-one-slot.md). Start the foreground worker on the approved collector host. To request historical work, queue a range for the same database. The worker processes it alongside current collection.

```sh
python -m wsprry_history backfill --from 2025-01-01T00:00:00Z --until 2025-01-02T00:00:00Z
python -m wsprry_history poll
```

Each explicit backfill accepts up to seven days. Reissuing it requests a fresh traversal. `poll --once` schedules eligible windows and tries one work item per source and lane, then exits. Check coverage to see what remains. The continuous worker schedules the last closed two-minute slot and a rolling 24-hour reconciliation range on each even UTC minute. It revisits eligible recent windows after an hour as capacity permits. Reconciliation starts at the beginning of each window so it can find rows inserted behind an earlier cursor. Catch-up speed depends on the number of bands, requests, and available source capacity. Reports that arrive outside the horizon need an explicit backfill.

| Source | Query scope | Shared request budget per Insights database |
| --- | --- | --- |
| `live` · wspr.live `wspr.rx` | Closed UTC slot, band, and enrolled reported spellings | 12 requests per rolling minute across polling, reconciliation, backfill, and the on-demand command |
| `wd` · direct WSPRdaemon `wsprdaemon.rx_ext` | Same scope plus exact dated site/receiver pairs | 6 requests per rolling minute, independent of ordinary collection |

Overlapping enrollments share one query per source, lane, band, and slot. Scheduled traversals allow four pages of 500 rows with one lookahead row per page, 2 MiB of response data in total, and a 24-second traversal budget. Duplicate cursor keys, truncation, malformed data, budget exhaustion, and outages prevent successful publication. The worker respects provider backoff and permits four non-deferred attempts per pending traversal. Across those attempts, the upper bounds are 16 page requests, 8 MiB of accepted response bodies, and four 24-second traversal budgets. Pure rate deferrals preserve the retry allowance. A dense interval that remains partial needs a reviewed retrieval change or a later explicit retry. Keep all clients using the same provider allowance on the same collector database and account for other users of a shared public IP.

## Connect Grafana

Configure a PostgreSQL data source in Grafana using a dedicated login with database connection permission. Grant it access to the four read-only views as the Insights database owner. Substitute the name of your existing viewer role.

```sql
GRANT USAGE ON SCHEMA wsprry_history TO history_viewer;
GRANT SELECT ON wsprry_history.reception_filters, wsprry_history.reception_detail,
    wsprry_history.reception_coverage, wsprry_history.reception_overlap TO history_viewer;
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

A failed refresh preserves the prior evidence. Identical retries deduplicate, differing bodies under one source identity remain disputed, and absence on replay does not delete history. The dashboard uses undisputed WSPR-2 observations. Inspect `reception_detail` for the original retained fields, parser, disputed flag, and mode classification. Ordinary code 1 is usable from January 17, 2023 UTC under the documented convention. Earlier ordinary records remain ambiguous. The direct decoder uses packet mode 2 for WSPR-2. Integer Hz and direct fractional MHz have separate representations. Raw metric, drift, receiver noise methods, and time offset retain their source meanings. Unknown spread units and unavailable reference evidence stay unknown.

Insights retains distinct reception revisions, enrollment evidence, and checkpoints. It has no automatic purge. The initial planning horizon is one year with a separate backup and recovery budget. Changing retention requires preserving evidence behind retained decisions and identifying expired coverage. [Capacity measurements and deployment gates](https://github.com/WsprryPi/Wsprry-Insights/blob/main/engineering/development/slice-b-reception.md)
