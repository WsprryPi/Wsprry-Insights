# WD10 per-receiver collection requirements

Insights will retain ordinary wspr.live spots and add WsprDaemon receiver decodes for the same completed frame. The collector schema may be redesigned and initialized in an empty database. Migration of existing pilot data is outside this work. Keep transmitter completion identity and Pi/Pico producer interfaces intact. [Provider agreement and HamSCI references](../../ROADMAP.md#planned-wsprdaemon-per-receiver-reports)

## Collection

For the selected transmitter callsign and bounded UTC interval, collect every WD10 receiver decode across all reporting callsigns and receiver designators. Any number of receivers may report the same frame under one callsign or across sites. If a response limit interrupts retrieval, keep the interval incomplete until all results have been retrieved.

- Replace the existing direct poller’s WD1 endpoint, roster-filtered query, and per-slot scheduling with HTTP GET to [WD10](http://wd10.wsprdaemon.org). Query `wsprdaemon.spots` for one transmitter callsign and a bounded UTC interval spanning closed slots. Put the output format in the SQL. Treat HTTP errors, ClickHouse exceptions returned with HTTP 200, malformed payloads, and incomplete reads as failures.
- Space polls at least ten minutes apart across the installation, including restart, retries, concurrent workers, and backfill. Cache successful intervals, including successful empty responses. Commit decoded rows and coverage together. Resume from durable progress, and retain failed or missing intervals for paced retry. Dashboard reads must use the local cache.
- Account for delayed uploads. Record the interval searched and when it was searched. Choose a collection delay using observed arrival times or provider guidance. Document the cutoff for coverage and how to repair a known gap within the agreed request budget.

## Data model and interpretation

- Retain source, original fields, and retrieval provenance for each observation. Confirm WD10 column types, mode and band encodings, row identity, duplicates, and correction semantics before choosing a uniqueness constraint. Keep repeat imports idempotent and preserve conflicting revisions for inspection.
- Keep transmitter callsign, UTC slot, band in its original units, normalized band, reported power and locator, reporting callsign, receiver designator, and reported receiver location. Preserve callsign spelling alongside any normalized search value. Treat sentinel or impossible coordinates as missing geometry while retaining the decode.
- Keep reported Hz and fractional MHz at source precision, SNR, time offset, drift, RMS and C2 noise, overload count, and reported version when supplied. Retain units and missing values explicitly. Prefer RMS noise for display. Record the source’s frequency precision separately from evidence of actual receiver resolution or clock accuracy.
- Collect all returned receiver designators, including previously unknown ones. Use the reporting callsign and designator for drill-down. Keep dated physical-device and shared-reference assignments separately for analyses that require them. A grid can contain several sites, and several receivers can share a clock.
- Show ordinary spots and direct decodes side by side with source, reporting callsign, and receiver designator where available. Count frames, reporting callsigns, identified receiver pairs, and decodes separately. Preserve uncertain cross-source overlap. Show the WsprDaemon credit and the receiving stations on dashboards and exported results. Keep frequency comparisons descriptive unless existing independent reference and transmitter evidence supports a calibration claim.

## Acceptance

Exercise the normal collection and dashboard paths with a disposable database and local fixtures first. Cover HTTP-200 exceptions, successful empty intervals, retries after interruption, repeated and conflicting rows, late arrivals, unmapped reports, and shared callsigns and clocks. Verify restart and backfill honor the installation-wide interval and that ordinary and direct records cannot inflate a combined count.

For a separately scoped live check, use AA0NT on 20 m at 2026-12-01 20:00 UTC. Rob reported 43 receivers for this frame, including five at KX4AZ/T. Store the full query result and verify that all returned decodes are available in the frame view. Then select KX4AZ/T in the dashboard to check the one-to-many relationship within a single reporting callsign. Rob’s five-receiver example comprises three KA9Q receivers at 14,097,099 Hz and two KiwiSDRs at 14,097,101 Hz, a 2 Hz spread. Use these historical counts only for the acceptance comparison. Record the actual full-frame and KX4AZ/T counts, retrieval time, and any differences from Rob’s report. Keep this comparison separate from synthetic fixture results.
