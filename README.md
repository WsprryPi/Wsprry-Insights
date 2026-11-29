# Wsprry History

Wsprry History collects completed WSPR frames from native Pi and Pico transmitters, retrieves wspr.live spots, and reports matched, ambiguous, and unmatched receptions. The first path runs on demand and stores its evidence in PostgreSQL. Station wiring, reference and sensor reporters, WSPRDaemon, and Debug logging are optional and the collector makes no requests to them.

The [implementation plan](docs/development/transmission-history-grafana-plan.md) governs the project. The [implementation TODO](TODO.md) tracks its five slices and links to their prompts. See the [contribution guide](CONTRIBUTING.md) for development and verification, and the [MIT license](LICENSE) and [third-party notices](THIRD_PARTY_NOTICES.md) for redistribution.

## Run one slot

Use Python 3.10 or later and a PostgreSQL database selected through standard libpq settings. The example assumes an existing database named `history` and a login that can create its `wsprry_history` schema. Run the commands from the repository or install the package into the Python environment on each participating host.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
export PGDATABASE=history
python -m wsprry_history init
```

When updating an existing collector database, rerun `python -m wsprry_history init`. It restores replay bindings from the stored Pico receipt positions and notices. Reimport retained native and Pico page exports to recover additional position bindings. Native terminal sequence positions from earlier imports can only be recovered from those exports.

On the station Pi, use its already provisioned `wsprry-history-reader` account and enabled observation socket. Set `PI_ID` to the enrolled **Pi executor ID**, including when reading attached Picos. The reader checks the socket owner, group, permissions, ACLs, and peer credentials, issues `describe`, and drains native `read` and durable `read_pico` through the advertised heads. A capture is a UTF-8 JSON document per line, including each major-1 response envelope. The reader needs no database credentials. Keep the export private.

```sh
umask 077
python -m wsprry_history capture --pi "$PI_ID" > frames.ndjson.tmp &&
    mv frames.ndjson.tmp frames.ndjson
```

Bring the completed file to the collector using a trusted transfer. Use a UTC even minute and a numeric wspr.live band, such as `3` for 80 m or `14` for 20 m. Select a slot covered by the frames. This command imports both streams, performs one bounded public query, and prints the report. Import each additional Pi's pages with its own enrolled ID.

```sh
python -m wsprry_history collect --pi "$PI_ID" --slot 2025-01-01T00:04:00Z --band 3 frames.ndjson
```

The same steps can run independently. Repeat `fetch` to reconcile late or corrected spots. Repeat `ingest` for late frames or receipt conflicts. `report` reads the stored observations and recomputes their associations without contacting a transmitter or wspr.live.

```sh
python -m wsprry_history ingest --pi "$PI_ID" frames.ndjson
python -m wsprry_history fetch --slot 2025-01-01T00:04:00Z --band 3
python -m wsprry_history report --slot 2025-01-01T00:04:00Z --band 3
```

## Read the report

`spot_counts` counts distinct wspr.live spot IDs in the selected band and two-minute window. Each spot has its receiver, reported call and frequency, decision, and candidate frame keys. A matched spot has one attributable completed frame. An ambiguous spot lists every eligible candidate. An unmatched spot has no supported assignment among the ingested frames. Unrelated stations in the same band and slot can therefore appear as unmatched.

`completed_frames` counts physical occurrences independently of the number of receiving stations. Each frame lists its confirmed and ambiguous spot IDs. `no_collected_match` means a successful fetch produced no attributable spot for that frame. `not_fetched` and `fetch_failed` distinguish missing coverage. After a failed refresh, `collect` prints the report and exits with a failure status. A previous successful snapshot stays visible with its retrieval timestamp and the error. If the first fetch fails, the report shows the imported frames and unknown reception coverage. Only frames with a known slot and supported band can appear in a slot report. An absent spot establishes neither transmitter failure nor receiver availability.

Matching uses the individual planned UTC start, compatible band and WSPR-2 mode, type-specific callsign or hash, encoded locator precision, advertised power, and nominal RF center. `--tolerance-hz` on `report` or `collect` sets the receiver frequency window. The default is the 5 Hz used in the verification fixtures. History checks the encoded identity against the 50-bit payload and the station details supplied for the frame. A contradiction leaves the completion visible as `incomplete_frame_evidence`. A Type 2 alias can match its encoded call. A Type 3 collision keeps multiple eligible frames ambiguous. A surviving hash candidate with a different callsign from the receiver’s expansion stays unmatched. Legacy mode code 1 through January 16, 2023 remains unresolved because it could also denote FST4W.

## Collection boundaries

The station exports only retained pages. Supply `--native-position` and `--pico-position` to resume from previously imported `next` tokens. An expired cursor or changed stream requires a fresh retained export and represents a coverage gap. Keep the last successfully imported file and positions until its replacement succeeds. A file is a trusted observation input, not an authenticated network submission. The collector validates its envelope, schema, stream positions, and executor binding. It excludes simulator evidence from operational counts. PostgreSQL imports the complete file in one transaction and deduplicates repeated physical occurrences across matching receipt copies. Reusing one publication position for different occurrences, conflicting terminals, and contradicted receipts withdraw the affected occurrences on subsequent reports, including after replay of the original pages.

Spot collection uses HTTPS GET against `wspr.rx`, with one band and a 120-second interval per request. It retains receiver fields and spot IDs at source precision. A successful refetch replaces the selected window atomically. A malformed response, more than 10,000 rows, or more than 8 MiB leaves previous observations in place and records a failed refresh. A spot ID appearing in two stored windows also marks the new fetch as failed. If wspr.live corrects the slot or band, refetch the old window and then the new one. Pace repeated requests within the provider's published limits. wspr.live provides data for free-access, noncommercial use. [WSPR Live documentation and conditions](https://wspr.live/)

The current deliverable is the command-line collector. Automatic polling, remote station forwarding, Grafana dashboards, and optional enrichments are described in the [History plan](docs/development/transmission-history-grafana-plan.md). It requires no producer changes.

## Verification

Run the cross-producer matching and metadata fixtures with the WsprryPi and WsprryPico checkouts alongside this repository. PostgreSQL integration tests create and remove uniquely named disposable databases on a test server. Supply libpq host, port, and credentials through the environment.

```sh
python -B tests/spot_matching/verify.py
HISTORY_TEST_ADMIN_DSN="dbname=postgres" python -B -m unittest discover -s tests -p test_collector.py -v
```
