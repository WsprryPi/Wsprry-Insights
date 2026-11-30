# First station

Use this walkthrough to add Insights to a working native WsprryPi station and follow one completed WSPR frame to its receiver reports. Have the collector administrator prepare the [collector](install-collector.md), its reachable address, and a database with known input history. Keep scheduled reception polling off for this one-slot check.

> On arm64 Raspberry Pi OS Bookworm or Trixie, use a WsprryPi build that can enable Insights forwarding from Setup. The [Trixie installer change](https://github.com/WsprryPi/WsprryPi/commit/62027619308717325e20b78df8894399cbbd86c2) identifies the revision exercised on the pilot station.

## Enroll the Pi from Setup

1. Open **Setup → Wsprry Insights** on the controller. On a transmitter's own Setup page, select **This Pi** under **Participating stations**. Check its full identity, then choose **Read station status**. If the section is absent, check the installed WsprryPi version. If the station is unavailable, verify the package on the selected Pi. Follow the [station installation guide](transmission.md#install-and-control-the-station-forwarder) if installation or upgrade is needed, then return to Setup. Arrange any required transmitter restart while the station is idle.
2. Have the station administrator configure the verified executor ID and an empty Pico assignment list for a native-only station. Enter the collector address in Setup, choose **Change collector enrollment**, review the Pi and destination, and confirm. The destination can remain pending while the collector administrator enrolls the Pi and transfers its station-bound credential. Follow the [protected destination procedure](transmission.md#change-a-stations-collector) for the current enrollment revision.
3. Choose **Read station status** again. Check that the expected collector is active and enrollment is ready. Record the UTC time of that transition so older retained frames can be identified. If forwarding is off, choose **Enable forwarding**, review the selected Pi and destination, and confirm. If Setup reports an unconfirmed change, read station status again before repeating the action. Check the running producer's observation state, the worker state, and the origin and time of a fresh acknowledgment. Resolve a pending restart before relying on new observations.
4. On the collector, set `PGDATABASE` to the pilot database and `PI_ID` to the same verified Pi. As an authorized database reader, check the first committed delivery. A health or boundary row can establish first contact.

```sh
psql -X -v ON_ERROR_STOP=1 -v pi="$PI_ID" <<'SQL'
SELECT received, kind, key_id, id
FROM wsprry_history.delivery
WHERE pi = :'pi'
ORDER BY received, id LIMIT 1;
SQL
```

## Capture the first normal frame

Have the independent reader ready before enrollment finishes. After the first normal native WSPR frame completes, follow [Capture frames on the station Pi](run-one-slot.md#capture-frames-on-the-station-pi) as the provisioned reader. The capture includes all retained observation pages and may include other slots or Pico pages. Keep the completed export private, transfer it to the collector, and verify that its SHA-256 matches the station copy. A producer restart can discard retained native pages.

If a separately authorized one-shot run needs the managed transmitter to stop, export its retained window first and check for an earlier completion. Have the reader observe the new process before the frame starts and save its full export before that process exits. Keep each process’s native position with its own export. The receiver-report lookup can wait until the two-minute UTC slot closes.

Find the first normal frame after enrollment in the native export pages. Look for a terminal whose context identifies the enrolled executor, `native_pi`, WSPR mode, and a finite frame. Both `outcome` and `source_outcome` must be `complete`, with `reason` and `cleanup` both `confirmed`. Keep the producer boot, run, and frame number with the executor identity. For that terminal's row, take the page's `next` position and replace the final dot-separated field with the row's decimal `seq` converted to 16 lowercase hexadecimal digits. Save that full position as `POSITION`. Use the selected frame's planned start to set `SLOT` to the corresponding even UTC minute and `BAND` to its numeric wspr.live band. Before importing anything, verify the forwarded event's publication position and terminal digest in the pilot database.

```sh
psql -X -v ON_ERROR_STOP=1 -v pi="$PI_ID" -v pos="$POSITION" <<'SQL'
SELECT d.id, d.position, t.frame_key, t.digest
FROM wsprry_history.delivery d
JOIN wsprry_history.transmission_origin o USING (pi, position)
JOIN wsprry_history.transmission_timeline t USING (frame_key)
WHERE d.pi = :'pi' AND d.position = :'pos'
  AND d.lane = 'native' AND d.kind = 'event'
  AND t.family = 'pi' AND t.mode = 'wspr';
SQL
```

Save the returned physical key as `FRAME_KEY`, including its JSON brackets and quotes. Compare the terminal digest with the installed collector's `wsprry_history.storage.digest(row["terminal"])` on the selected capture row. The SHA-256 of the whole file verifies transfer. An absent row leaves forwarding unverified, even if the independent reader captured a completion.

## Read the slot and check replay

After the slot closes, run the authorized ordinary-feed fetch once. Record its exit status, then run the report separately so you can inspect an unsuccessful retrieval offline.

```sh
py=/opt/wsprry-history/bin/python
"$py" -m wsprry_history fetch --slot "$SLOT" --band "$BAND"
```

At each of three checkpoints, run the following checks in a private directory and save the report and query output under a distinct name before continuing. Start with forwarding alone. Then set `CAPTURE` to the verified file and run `"$py" -m wsprry_history ingest --pi "$PI_ID" "$CAPTURE"` to completion. Check again, repeat the import with the identical file, and check a third time. Each report reads the stored reception snapshot.

```sh
"$py" -m wsprry_history report --slot "$SLOT" --band "$BAND" --sources live >slot-report.json
"$py" - "$FRAME_KEY" slot-report.json <<'PYTHON'
import json
import sys

key = json.loads(sys.argv[1])
with open(sys.argv[2], encoding="utf-8") as stream:
    report = json.load(stream)
matches = [frame for frame in report["frames"] if frame["key"] == key]
print("Occurrences in report:", len(matches))
for frame in matches:
    print(frame["digest"], frame["eligible"], frame["status"])
if len(matches) != 1:
    raise SystemExit("Expected one occurrence of the selected frame")
PYTHON
psql -X -v ON_ERROR_STOP=1 -v key="$FRAME_KEY" <<'SQL'
SELECT count(*) AS occurrences, min(digest) AS terminal_digest
FROM wsprry_history.transmission_timeline WHERE frame_key::jsonb = :'key'::jsonb;
SQL
```

Expect one timeline occurrence and one matching element in the report at each checkpoint. Check the same publication binding and terminal digest after each import. Compare spot IDs, receivers, decisions, and competing candidate keys in the three reports. Use the timestamp and snapshot membership to distinguish reports from the fresh fetch. The provider query covers the whole band, so other transmitters may appear. [Read the report](read-the-report.md)

| Slot report | Interpretation |
| --- | --- |
| Conducted 20 m pilot. Successful fetch, complete live coverage, eligible frame, and `no_collected_match`. | The snapshot contained 1,045 reports for the band and slot. Zero were candidates for the selected frame. |
| Hardware-free timeout fixture. `fetch_failed` with a previous `last_success`. | The older snapshot may still supply visible reports. Reception remains unverified for the failed attempt. Check the error and obtain permission before retrying a single-fetch pilot. |
