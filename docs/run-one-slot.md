# Run one slot

## Prepare the collector

Use Python 3.10 or later and a PostgreSQL database selected through standard libpq settings. The example assumes an existing database named `history` and a login that can create its `wsprry_history` schema. From a checkout of Wsprry Insights on each participating host, install the package into a virtual environment.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
```

On the collector host, select the database and initialize its schema.

```sh
export PGDATABASE=history
python -m wsprry_history init
```

When updating an existing collector database, rerun `python -m wsprry_history init`. It restores replay bindings from the stored Pico receipt positions and notices. Reimport retained native and Pico page exports to recover additional position bindings. Native terminal sequence positions from earlier imports can only be recovered from those exports. Schema version 1 also keeps distinct public spot revisions and records when Insights first retains each newly imported terminal at its source position. Earlier refreshes and original import times cannot be recovered from the current snapshot. The upgrade preserves existing evidence, including older mode-only non-WSPR witnesses whose terminal details were unavailable. A retained mode-only witness keeps that physical execution unresolved even if a later export supplies a completion, because the original collector discarded the outcome needed to reconcile the two.

## Capture frames on the station Pi

On the station Pi, use its already provisioned `wsprry-history-reader` account and enabled observation socket. Set `PI_ID` to the enrolled **Pi executor ID**, including when reading attached Picos. The ID consists of 32 lowercase hexadecimal characters. The reader checks the socket owner, group, permissions, ACLs, and peer credentials, issues `describe`, and drains native `read` and durable `read_pico` through the advertised heads. A capture is a UTF-8 JSON document per line, including each major-1 response envelope. The reader needs no database credentials. Keep the export private.

```sh
PI_ID=your_enrolled_pi_executor_id
umask 077
python -m wsprry_history capture --pi "$PI_ID" > frames.ndjson.tmp &&
    mv frames.ndjson.tmp frames.ndjson
```

## Collect one slot on the collector host

Set `PI_ID` on the collector to the same Pi executor ID used for capture. Bring the completed file to the collector using a trusted transfer. Use a UTC even minute and a numeric wspr.live band, such as `3` for 80 m or `14` for 20 m. Select a slot covered by the frames. This command imports both streams, performs one bounded public query, and prints the report. Import each additional Pi's pages with its own enrolled ID.

```sh
python -m wsprry_history collect --pi "$PI_ID" --slot 2025-01-01T00:04:00Z --band 3 frames.ndjson
```

The same steps can run independently. Repeat `fetch` to reconcile late or corrected spots. Repeat `ingest` for late frames or receipt conflicts. `report` reads the stored observations and recomputes their associations without contacting a transmitter or wspr.live.

```sh
python -m wsprry_history ingest --pi "$PI_ID" frames.ndjson
python -m wsprry_history fetch --slot 2025-01-01T00:04:00Z --band 3
python -m wsprry_history report --slot 2025-01-01T00:04:00Z --band 3
```
