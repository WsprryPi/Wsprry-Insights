# Slice B acceptance and handoff

The scheduled collector, explicit backfill, schema version 2, and Grafana reception dashboard were exercised with synthetic source responses, PostgreSQL 17, zero transmitter frames, and Grafana 12.3.0. The [operator manual](../../docs/reception.md) covers enrollment, source conventions, commands, and viewer grants. The [dashboard definition](../../grafana/reception.json) runs against that viewer role.

## Evidence by acceptance criterion

| Criterion | Exercise and result |
| --- | --- |
| Source identity and scope | Enroll two callsigns in overlapping windows. The scheduler creates one traversal per source, band, scope, slot, and lane. An unapproved callsign fails validation. An ambiguous alias stays out of metrics. Missing roster coverage blocks direct requests. Revocation during a response prevents publication. |
| Positive exhaustion and budgets | Test cap−1, cap, cap+1, an ID above 2⁶³, tied keys, a lost lookahead row, four dense pages, malformed JSON, body/time limits, and a shared rolling-minute quota. A partial or failed traversal preserves the last successful scan and its rows. Independent source backoff honors HTTP 429. |
| Replay and corrections | Interrupt a worker, replay an identical response, insert a late lower ID, remove an upstream row, and return an older variant after a correction. A correction crossing a date and band disputes both variants across all affected windows. No arrival-order winner enters definitive counts. |
| Upgrade | Migrate a populated version-1 slot snapshot with a subsequent failed refresh. Preserve its parser, original last-success timestamp, and failure, with no invented scheduled traversal. The foundation suite also tests an interrupted pre-versioned migration and an unknown sighting time. |
| Receiver and reference evidence | Two receiver designators share one extended ID. Replace a physical device at a period boundary. Exercise shared references, suspect and expired evidence, and missing lock. Preserve fractional MHz, the original integer Hz, decoder context, and raw metric. A noise-only row fails decode validation. |
| Cross-source overlap | Three reports under one reporting callsign initially remain unresolved. An explicit exact-revision link collapses one proven replica, leaving the other extended receiver distinct. Other-source outages leave the ordinary source usable. |
| Reception metrics | Execute every dashboard query against the fixture, including each source selection. The one-day dataset gives 40 ordinary reporting callsigns, 72 received cycles, and 2,880 reports per band. Each populated hour/band cell contains three received cycles. Six direct devices at three reporting sites produce 432 reports per band. Across both bands, 432 ordinary and 864 extended rows are possible overlaps, so the combined count is withheld. |
| Desktop and mobile | Load populated, empty, stale, partial, and provider-error states in Chrome at 1,440 × 950 and 390 × 844. Scroll the dashboard, operate native filter controls by keyboard, check textual coverage labels, and verify the Grafana data-source responses and viewport width. The empty day shows “No scans.” An outage keeps the last successful rows and displays the failed source separately. [Desktop fixture](reception-evidence/desktop.png) · [Mobile partial fixture](reception-evidence/mobile-partial.png) |

The full collector suite passed 47 tests, including the [reception regressions](../../tests/test_reception.py). The pinned matching and encoder suite passed 59 tests. The [verification instructions](../../CONTRIBUTING.md#verification) also exercise both pinned encoder sources and the strict Sphinx handbook build. Reassessment identified and corrected an implicit table permission in the viewer path, an enrollment change during traversal, ambiguous replica accounting, and a repeated scan of overlapping rows. The revised overlap query used zero temporary blocks on the one-day fixture. Before the query change, the same selection repeatedly read approximately 5.6 million temporary blocks.

## Measured capacity and retention

The [capacity fixture](../../tests/reception_sample.py) covers January 1, 2025 UTC, one synthetic transmitter callsign, two bands, and three two-minute slots per hour. Each of 144 slot/band windows contains 40 ordinary rows and six direct rows. Each provider needed 144 single-page requests, averaging 0.10 requests per minute across the modeled day. The test generated the responses in memory and used the production parser, rate-ticket writes, and publication transaction. This measures retained data and local resource use. Live network latency, a site's actual traffic, and sustained polling throughput require separate qualification.

| Measured bytes unless indicated | Ordinary | Incremental direct SigMonD |
| --- | ---: | ---: |
| Distinct retained rows | 5,760 | 864 |
| Simulated HTTP body bytes | 1,334,456 | 343,592 |
| Retained fields, JSONB rendered as text | 1,308,248 | 345,752 |
| Revision heap | 2,359,296 | 589,824 |
| Revision indexes | 794,624 | 180,224 |
| Total revision relation, including auxiliary storage | 3,186,688 | 802,816 |
| Database growth during source traversal | 3,194,880 | 860,160 |
| WAL generated during source traversal | 4,355,816 | 1,058,136 |
| Intake temporary-file bytes | 0 | 0 |

Enrollment and initial checkpoint creation added 212,992 database bytes and 196,456 WAL bytes before ingestion. Total growth from the empty initialized schema was 4,268,032 bytes. Total WAL was 5,610,408 bytes. A custom-format `pg_dump -Fc` of the full sample database occupied 442,418 bytes. Restoring the dump into a fresh database reproduced both source counts. Raw-field text bytes, heap, and indexes describe overlapping representations and must not be added to database growth. All nine dashboard queries also reported zero temporary blocks under `EXPLAIN (ANALYZE, BUFFERS)` at the sample size. PostgreSQL page allocation, WAL full-page writes, repetitive fixture values, and compression will vary across installations.

At exactly this daily mix, repeating the measured growth for 365 days gives **1.56 GB of primary storage** in decimal units, including about **0.31 GB** for extended-source ingestion after queue creation. The modeled year has 2,102,400 ordinary and 315,360 extended reports. Use approximately 553 and 929 bytes per retained ordinary and extended revision respectively as starting relation-size coefficients. Budget checkpoint growth separately by enrolled slot/band, source, and lane, including quiet windows. Continuous enrollment on two bands creates up to 5,760 live and recent source/lane windows per day, twenty times the 288 backfill scan rows in this sample. Retries, new revisions, uncoalesced scopes, wider date ranges, configuration churn, temporary query space, and maintenance can materially change costs. WAL volume is generated traffic. Peak retained WAL depends on backup and replication policy.

Retain one year of spot revisions and coverage as an initial planning target, plus the dated enrollment and reference evidence needed to interpret them. No automated purge is implemented. Re-size with representative local workload, quiet-window overhead, restore tests, and peak concurrent query/import usage before selecting the VM or Pi storage. Reserve independent space for WAL, maintenance, backups, and restore staging. Production compression and backup retention require representative restore evidence.

## Input for Slice D

Use the numeric ordinary source ID in the `wspr.live/wspr.rx` namespace and the tuple of exact ID, site, and receiver in the direct `wsprdaemon/rx_ext` namespace. Each key has a digest per retained body. `reception_detail` supplies source seconds, fields, parser, first observation, first scheduled scan where known, dispute status, callsign association, mode, and dated receiver/reference evidence. `reception_overlap.reception_key` gives the common identity for reviewed replicas. Withhold an exact combined total for any selection with unresolved overlaps. `reception_coverage` separates attempt state, last successful traversal, previous row count, and source backoff under the currently applicable scope. Join a scheduled revision’s first scan to its scan ID and scope digest. Retain lane and source when interpreting a slot with mixed coverage. A successful traversal describes the provider result at reconciliation time.

Production source permission, terms for the intended dashboard audience, quotas shared across clients, live schema/units, the real SigMonD roster and reference evidence, and deployment/storage sizing remain open. No source fallback, station forwarding, RF operation, or calibration qualification was exercised. [Governing source and access decisions](transmission-history-grafana-plan.md#spot-collection)
