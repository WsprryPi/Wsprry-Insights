# Collection coverage

## Retained station frames

The station exports only retained pages. Supply `--native-position` and `--pico-position` to resume from previously imported `next` tokens. An expired cursor or changed stream requires a fresh retained export and represents a coverage gap. Keep the last successfully imported file and positions until its replacement succeeds. A file is a trusted observation input, not an authenticated network submission. The collector validates its envelope, schema, stream positions, and executor binding. It excludes simulator evidence from operational counts. PostgreSQL imports the complete file in one transaction and deduplicates repeated physical occurrences across matching receipt copies. Reusing one publication position for different occurrences, conflicting terminals, and contradicted receipts withdraw the affected occurrences on subsequent reports, including after replay of the original pages.

## Spot retrieval and corrections

Spot collection uses HTTPS GET against `wspr.rx`, with one band and a 120-second interval per request. It retains receiver fields and spot IDs at source precision. A successful refetch replaces the selected window atomically. A malformed response, more than 10,000 rows, or more than 8 MiB leaves previous observations in place and records a failed refresh. A spot ID appearing in two stored windows also marks the new fetch as failed. If wspr.live corrects the slot or band, refetch the old window and then the new one. Pace repeated requests within the provider's published limits. wspr.live provides data for free-access, noncommercial use. [WSPR Live documentation and conditions](https://wspr.live/)
