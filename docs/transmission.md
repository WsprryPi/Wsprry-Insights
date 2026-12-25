# Transmission collection and timeline

The station reader follows native Pi publications and the enrolled Pi’s Pico receipt store. Its forwarder saves eligible evidence locally and sends it to Insights over HTTPS. A station can continue collecting while central ingestion is offline. The [one-slot commands](run-one-slot.md) remain available for bounded, trusted-file backfill.

## Install and control the station forwarder

On 64-bit Raspberry Pi OS Bookworm or Trixie, verify the station archive’s SHA-256 against its build record. Run the following as the local administrator from the directory containing that archive. A fresh install creates the dedicated accounts, runtime, and services with forwarding off. Use the same command for an unattended upgrade. It retains the saved preference, queue, credentials, and checkpoints. If adopting a manual installation with ambiguous intent, review its services and specify an explicit `--forwarding on` or `--forwarding off`. These flags also work for existing unattended callers.

```sh
sudo python3 -I wsprry-history-station-0.1.0.pyz
sudo /opt/wsprry-history/bin/python -I -m wsprry_history.station_control status
sudo /opt/wsprry-history/bin/python -I -m wsprry_history.station_control enable
```

The installed control works without the archive or a checkout. Use `disable` to stop the reader and forwarder and retain station data. Use `enable` to resume. Both commands accept repeats. Before enrollment, enabling saves the choice for boot and both workers wait for the remaining inputs. The WsprryPi transmitter owns its observation startup option and any restart. Its existing installer can configure that option. Changing the local forwarding preference leaves the transmitter running.

All three operations require local root authority. Read stdout as one JSON document. Successful operations exit 0. A freshly installed, unenrolled station returns the following result.

```json
{"version":1,"ok":true,"forwarding":false,"enrollment":"pending","missing":["reader.json","forwarder.json","credentials/token"],"invalid_input":null,"reader":"inactive","forwarder":"inactive","forwarder_boot":"disabled","producer":"unknown","last_acceptance_unix":null}
```

`forwarding` is the saved choice. `reader` and `forwarder` are observed systemd active states and `forwarder_boot` is the forwarder’s systemd unit-file state. `enrollment` is `pending`, `ready`, or `invalid`. Inspect `missing` or `invalid_input` for a fixed input name when available. `producer` is `unknown` because this control does not query the transmitter. `last_acceptance_unix` is the last locally recorded durable collector acknowledgment in UTC epoch seconds, or `null` when unavailable. This reports historical delivery independently of local readiness.

An unsuccessful operation exits 1 and returns a code, for example `{"version":1,"ok":false,"error":"installation_incomplete"}`. Finish an interrupted installer with its compatible archive before changing the preference. For `invalid_configuration`, correct the input identified by status. For `runtime_changed`, invoke the command again through the installed path to use the upgraded runtime. For `unit_conflict`, review the installed unit files and systemd overrides. The control accepts the same resource limits as the installer and refuses to start a conflicting unit. For a service failure or an interrupted control request, read status and repeat the same desired operation after correcting the cause. Invalid command-line usage exits 2. A missing installed interpreter, a missing module, or a response without the expected version and shape indicates the interface is unavailable. Keep the saved choice unknown until the station returns valid readback. The human-readable command remains `sudo /opt/wsprry-history/bin/python -I -m wsprry_history.install_status`.

### Remove the station workers

Disable forwarding in WsprryPi and wait for both workers to stop. If the station uses an administrator-managed observation override, have its owner retire that override first. Complete any pending installation. From a verified Insights source tree containing the standalone removal tool, preview the exact paths, then apply the same check and removal.

```sh
sudo python3 -I packaging/install/remove_station.py
sudo python3 -I packaging/install/remove_station.py --apply
```

The tool detaches the station runtime and removes its systemd units, installation guards, and receipt. It leaves WsprryPi, the collector, credentials, configuration, queued evidence, service accounts, and cached releases in place. Pending work, changed units, or unexpected ownership require review. Rerun the command after resolving a conflict or interruption. This operation does not revoke credentials or erase the station.

Reinstall with the verified station archive and an explicit forwarding choice. Use `sudo python3 -I wsprry-history-station-0.1.0.pyz --forwarding off` to review the retained enrollment before resuming forwarding in WsprryPi.

## Change a station’s collector

Use this procedure to move a Pi’s queued and future observations to another HTTPS collector. The old collector can be permanently offline. Each selected Pi keeps its own queue, both source checkpoints, identity, Pico assignments and forwarding preference. An opted-in station with a configured reader continues capturing during the move. A station saved off waits for explicit enable. Normal queue capacity and retention limits still apply.

Run the following through the authorized management process **on the selected Pi**. For first enrollment, first install its independently verified, root-owned `reader.json` as described under [Enroll a station](#enroll-a-station). The destination request cannot identify an unconfigured Pi. Read the current state, show the Pi and original and proposed destinations to the operator, and obtain confirmation before submitting the move.

```sh
ctl() { sudo -n /opt/wsprry-history/bin/python -I -m wsprry_history.station_control "$@"; }
ctl destination
ctl request-destination "$pi" "$reviewed_revision" "$new_origin" "$request_id"
ctl destination
ctl enable-destination "$pi" "$current_revision" "$reviewed_origin"
```

Supply the Pi ID from trusted local enrollment and the opaque revision from the station’s readback. Generate a fresh request ID of 32 lowercase hexadecimal digits for each separately confirmed move, for example with `openssl rand -hex 16`. Retry a lost reply with the original arguments and ID. An exact retry returns current station state, including any later decision. Reusing the ID with different inputs exits 1 with `request_id_conflict`. A new request based on an old preview returns `stale_revision`. A mismatched Pi or origin returns `identity_mismatch` or `destination_mismatch`. A replaced local reader identity returns `identity_changed`. Read the station again before asking for another confirmation. Use the conditional enable command when the operator is enabling for a displayed destination. Ordinary enable or disable only changes the preference.

Use an HTTPS origin with an ASCII hostname, IPv4 or bracketed IPv6 address and optional port. Hostname case, an optional trailing slash and the default port 443 normalize to the same origin. Keep credentials, query parameters and paths out of this field. Legacy configuration can also contain the fixed `/v1/batches` upload path. A move to an origin with a locally retained enrollment for this Pi can use that enrollment immediately. For a new origin, `active` still identifies the former configuration and `pending` identifies the requested replacement. Uploads to both are held while pending.

Here is a readback after moving away from a previously successful collector. Pi and revision values are illustrative.

```json
{"version":1,"ok":true,"pi":"11111111111111111111111111111111","active":"https://old.example","pending":"https://new.example:8443","revision":"1234567890abcdef1234567890abcdef1234567890abcdef1234567890abcdef","enrollment":"pending","missing":["destination_credential"],"forwarding":true,"forwarder":"active","upload_permitted":false,"remote":null,"last_acceptance_unix":1796054939,"last_acceptance_origin":"https://old.example"}
```

Before a request, `pending` is null. An unenrolled station can also have a null active origin or Pi. After protected provisioning, `active` identifies the new origin, `pending` becomes null, and the revision changes. With forwarding on, `upload_permitted` can now be true. `forwarder` is the observed systemd worker state. `remote` reports the current enrollment’s last observed batch result, such as `"403"`, `"withheld"` or `"accepted"`. A null value means no result is available. Only `last_acceptance_unix` together with its known `last_acceptance_origin` supplies historical evidence of durable acceptance at that address. An older receipt can have an unknown origin. A service start, verified certificate, or saved preference alone establishes no central acceptance.

For a compact readback, run the following command at each stage. With an existing enrollment at `old.example`, the three lines below show the projection before the move, while awaiting the new credential, and after a durable acceptance at the replacement.

```sh
ctl destination | jq -c '{active,pending,upload_permitted,last_acceptance_origin}'
```

```json
{"active":"https://old.example","pending":null,"upload_permitted":true,"last_acceptance_origin":"https://old.example"}
{"active":"https://old.example","pending":"https://new.example:8443","upload_permitted":false,"last_acceptance_origin":"https://old.example"}
{"active":"https://new.example:8443","pending":null,"upload_permitted":true,"last_acceptance_origin":"https://new.example:8443"}
```

Use the replacement collector’s existing enrollment, grant and private token issuance workflow. If the Pi already has appropriate authorization there, use a suitable credential for that destination. For a private CA, independently verify the certificate and install the public trust bundle on the station as root at `/etc/wsprry-history/destination-ca-REVISION.pem`, substituting the **current** revision returned for the pending request. Use root ownership and mode 0644. For system trust, omit `--private-ca`. From a trusted transfer host with the updated helper, run the following with a verified SSH host key and a mode-0600 token file.

```sh
python -m wsprry_history.provision send "$ssh_destination" "$private_dir/token" \
  --known-hosts "$verified_hosts" --destination "$pi" "$current_revision" "$new_origin" --private-ca
```

An existing transfer installation can instead invoke the fixed station receiver through verified SSH and pass the new token on standard input. The installed receiver is `sudo -n /opt/wsprry-history/bin/python -I -m wsprry_history.provision receive --destination PI REVISION ORIGIN`, with the optional private CA flag. The receiver verifies TLS before installing the enrollment. Confirm the first durable acceptance at the replacement. Subsequent rotations use scoped receive, rollback and confirm with that destination and a fresh readback revision. Scoped rotation retains its existing CA unless a new verified bundle is supplied. The original unscoped credential procedure remains available on stations that have never used a destination request.

A managed station keeps its route and request history in `/etc/wsprry-history/station-destinations.sqlite` and root-only enrollment profiles in its credentials directory. Back up the protected configuration as a consistent unit with the station spool. Manage the destination through the installed interface. Local reader enrollment changes and committed destination or credential operations invalidate previews. Before the first move, changes to the legacy configuration, trust and credentials also invalidate them. Worker activity and new acknowledgments leave the revision stable.

For programmatic callers, a supported destination command exits 0 with one version-1 JSON object including `active`, `pending` and `revision`. An operation failure exits 1, for example `{"version":1,"ok":false,"error":"stale_revision"}`. Invalid usage exits 2. A missing module, unsupported subcommand or incompatible response means this interface is unavailable. On an installation hold, complete the compatible station installer and read back before retrying. If provisioning loses its reply, use destination readback to discover whether the revision advanced before attempting another transfer. Keep credentials and trust material on the protected provisioning path.

| Result | Operator action |
| --- | --- |
| `invalid_origin` or `invalid_request_id` | Correct the HTTPS origin or use a 32-character lowercase hexadecimal request ID. |
| `identity_mismatch`, `identity_changed`, `stale_revision`, or `destination_mismatch` | Read the target again and review its independently established Pi identity, destination and revision. |
| `request_id_conflict` | Check the original request. A separately confirmed change needs a fresh ID. |
| `credential_origin_conflict` | Obtain a credential issued for this Pi at the selected origin. |
| `destination_revision_required` | A managed station needs scoped receive, rollback or confirm with its current revision. |
| `destination_provision_failed` or `invalid_credential` | Verify the selected origin, TLS name, CA, protected file permissions and transfer input, then read back before retrying. The provisioning command reports errors on standard error and exits nonzero. |
| `enrollment_pending`, `no_rollback`, or `confirm_rotation_first` | Review the current enrollment and last confirmed delivery. Complete the pending transfer or resolve the existing rotation before starting another. |
| `invalid_profile`, `invalid_configuration`, or `unavailable` | Review protected local enrollment, installation and service state. Keep the delivery outcome unknown until readback succeeds. |

## Enroll a station

Start with [Install the collector](install-collector.md) and install the station package. Enable forwarding with the installed station control and configure observation on the transmitting Pi. The station can report *installed, awaiting enrollment* before identity, trust, or credentials have been provisioned. Obtain the Pi identity and any Pico assignment and epoch from the station owner.

1. On the collector, run the following commands as the selected database owner. Use the installed interpreter, set `PGDATABASE` to the installed database, and use a private transfer directory. Commission each explicitly authorized Pico assignment. A native-only station needs just enrollment and credential issuance.

```sh
export PGDATABASE=station_history
python=/opt/wsprry-history/bin/python
"$python" -m wsprry_history.admin enroll "$pi" "$station_label" "$enrollment_evidence"
"$python" -m wsprry_history.admin commission "$pi" "$pico" "$assignment" "$epoch" "$commission_evidence"
"$python" -m wsprry_history.admin issue "$pi" "$private_dir/token"
```

2. On the station, use the installed, root-owned configuration directories. Install `reader.json` and `forwarder.json` as root, writable only by root. Reader configuration has the shape `{"pi":"<32 lowercase hex>","assignments":[{"pico":"<32 lowercase hex>","assignment":"<32 lowercase hex>","epoch":"1"}]}`. An empty assignments array enables native collection with Pico payloads excluded. Forwarder configuration has the shape `{"pi":"<same Pi ID>","endpoint":"https://collector.example.org:8443","ca":null}`. A null CA selects system trust. For a private CA, provision the verified trust bundle out of band as `/etc/wsprry-history/collector-ca.pem` and put that exact path in the `ca` field.
3. Verify the station SSH host key independently and record it in a dedicated known-hosts file. The authorized transfer administrator needs permission to run the fixed root receiver. Run `systemctl daemon-reload` on the station. Transfer the token on standard input using the command below. The receiver verifies collector TLS before replacing the token (0600), syncs the file and directory, and restarts the forwarder when forwarding is enabled. Its unit starts the reader as a dependency.

```sh
python -m wsprry_history.provision send "$ssh_destination" "$private_dir/token" --known-hosts "$verified_hosts"
python -m wsprry_history.admin key-status "$pi"
```

Confirm a durable first delivery centrally and remove the temporary transfer files from both hosts. Preserve the installed root credential sources. The opted-in forwarder checks provisioning at every boot. The disposable [systemd fixture](https://github.com/WsprryPi/Wsprry-Insights/blob/main/tests/systemd_fixture.sh) demonstrates the host-specific steps on a synthetic station.

## Rotation, trust, and Pico moves

The central database stores the token digest. Review `key-status` for rotation due at day 60, a warning with 14 days remaining, and expiry at 90 days. Use `admin rotate PI OLD_KEY_ID NEW_FILE` and transfer as above. The old token expires at the earlier of its original expiry and seven days after rotation. The first durable acceptance with the replacement also retires the old token. Check `admin key-status PI` and the collector's `delivery` rows for the first durable acceptance under the replacement key ID and the retirement time of the old key. On a station managed through Setup, use a fresh destination readback for each step. Transfer with `--destination PI REVISION ORIGIN`, then, after central verification, run `sudo /opt/wsprry-history/bin/python -I -m wsprry_history.provision confirm --destination PI REVISION ORIGIN` using the new revision. If transfer fails, inspect readback and central key status before retrying. Scoped `rollback --destination PI REVISION ORIGIN` is available only while the old key is valid and the replacement has no durable acceptance. A legacy unscoped enrollment uses `provision rollback` or `provision confirm` on the station. Revoke a lost or suspect key with `admin revoke KEY_ID`, disable a station with `admin disable PI`, and record a suspect interval using `admin suspect KEY_ID FIRST_UTC UNTIL_UTC EVIDENCE`. Inspect `delivery_provenance` for affected IDs and receipts. Replace lost credentials by issuing fresh ones after revocation.

Monitor certificate expiry and the station clock. For private CA rollover, establish trust in both roots, switch the collector chain, verify a durable delivery from each station, and then remove the old root. If TLS, DNS, time, or credential validation fails, correct the configuration and restart the forwarder. Its persistent queue survives. Certificate checking and redirect rejection apply to every upload.

Before a Pico move, drain the former station where possible. Record its verified durable producer retirement, assignment, receipt-store incarnation, and last published position. Run `admin retire ASSIGNMENT POSITION EVIDENCE`. Independently verify commissioning at the destination, then run `admin commission` with the new binding. Use a new assignment for a return move. Update the reader allowlists on the affected stations and restart the readers. Withhold destination activation if retirement evidence is missing. Old authorized backlog may drain for seven days, through the closed numeric position in its original incarnation. A withheld record remains queued subject to ordinary age and explicit loss accounting.

## Queue, replay, and recovery

The forwarder owns `/var/lib/wsprry-history-forwarder/queue.sqlite`. Read `python -m wsprry_history.station status` as the forwarder with its configured groups. It reports each source checkpoint, pending count, physical bytes, pressure, and last durable success. Evidence and source progress commit together. A receipt into the Pi, a checkpoint in the station queue, and a central acceptance are three different events. Restart the forwarder to retry from its durable checkpoints. A database outage or rejected upload can delay delivery while capture continues. An invalid producer page holds its checkpoint. A changed stream, policy, or retained window records a boundary. Unknown loss can persist across reconnects.

The queue budgets 448 MiB for ordinary evidence within a 512 MiB total, allows for journal overhead, and preserves a 1 GiB ordinary free-space floor. At pressure it records affected ranges in the reserve. If a loss decision cannot commit, the checkpoint stays put. Status warns at 75% and becomes critical at 90% of total physical capacity. Evidence reaching seven days may be replaced by a durable loss marker. For backfill, use trusted captures only within their original station, assignment, and retention authority. Preserve native and Pico identities and their ordering.

The Pi keeps local History across backend restarts and shares 256 MiB between native and enrolled Pico publications. Both use seven days of trusted elapsed time. Pressure can expire younger publications, oldest first. The station forwarding queue has its own checkpoints and storage budget. If the station reader falls behind, the collector's `wsprry_history.publication_gaps` view gives the first and last missed publication ordinals and their count for that stream. The number of missed transmissions remains unknown. Pico-reported Gaps describe loss before the Pi committed a publication. Queue loss describes evidence lost after the reader received it.

For a coordinated upgrade from the trial producer, quiesce capture and keep the previous collector available until the forwarder has received durable acknowledgments for every queued item. An offline collector delays the switch. Keep the queue and both checkpoints in place through interruptions. Upgrade the producer, station, and collector together after the drain. The Pico reader resumes an issued checkpoint in the same store. The durable Pi stream starts a new scope and records unknown coverage across the old native checkpoint.

Back up PostgreSQL with `pg_dump -Fc --exclude-table-data=wsprry_history.ingestion_fence`. Keep grant, retirement, and revocation records independently of the backup. Save recent station acknowledgments with `python -m wsprry_history.station receipt` as the forwarder. An individual receipt covers its accepted batch IDs and content digests. For longer recovery coverage, keep external receipts or database WAL through the required recovery point. Insights keeps identity, conflict, publication, and receipt witnesses. When expiring raw evidence under an approved retention policy, stop writers, remove dependent raw origin rows, and retain the compact witnesses. The project does not automatically purge central data.

Follow [Verify an isolated restore](#verify-an-isolated-restore) to check the target and compare the snapshot while ingestion and polling are stopped. Then run `admin restore-hold EVIDENCE` on the isolated copy to invalidate restored keys, disable stations, suspend grants, and close the fence. Compare queued and acknowledged evidence with the `admin reconcile RECEIPT_FILE` results. The review table records missing acknowledged IDs and uncertain extent. A matching last batch alone cannot establish completeness across the outage. Recover missing evidence only from authorized retained inputs and record unrecoverable coverage. Resume individually verified stations with `admin resume PI EVIDENCE`, confirm still-current assignments with `admin confirm-grant ASSIGNMENT EVIDENCE`, issue replacement keys, and activate a fresh fence. Replace the central runtime fence and restart ingestion only after the review. Recheck first deliveries and overdue stations.

## Read the timeline

Import the [Grafana dashboard](https://github.com/WsprryPi/Wsprry-Insights/blob/main/grafana/transmission.json), select the PostgreSQL data source, and set a UTC range. Use a dedicated viewer role with these grants.

```sql
GRANT USAGE ON SCHEMA wsprry_history TO history_viewer;
GRANT SELECT ON wsprry_history.transmission_timeline, wsprry_history.transmission_executor,
    wsprry_history.transmission_origin, wsprry_history.health_executor,
    wsprry_history.collection_health, wsprry_history.station_delivery_health,
    wsprry_history.pico_gap_coverage, wsprry_history.linked_frame, wsprry_history.linked_candidate,
    wsprry_history.frequency_evidence TO history_viewer;
GRANT SELECT (frame_key,digest,epoch) ON wsprry_history.frequency_binding TO history_viewer;
GRANT SELECT (epoch,executor_key,boot,first_slot,until_slot,reference_mode,manual_ppb) ON wsprry_history.frequency_epoch TO history_viewer;
```

**Frequency recommendation by period** opens with the selected UTC range. Within that range, each row covers a stretch of frames from one physical transmitter at one planned RF frequency with consistent recorded calibration settings. A WSPR-2 transmission is one 110.592-second frame in a two-minute slot. Completed frames and reported cycles are separate counts.

The panel uses independently attributed ordinary wspr.live reports, including reports outside the receiver frequency screen. It first takes the median report per callsign and cycle, then the median across reporting callsigns for each cycle. The trial RF shift is the opposite of the median of the earlier half of those cycle offsets, rounded to a whole Hz. The extra cycle in an odd sample goes in the earlier half. A positive shift means raise the emitted RF frequency. A backend-specific ppm control may use a different sign.

The later half tests the proposed shift using only returning reporting callsigns. For each later cycle the panel measures the median reduction in absolute offset that the trial shift would have produced. It recommends trying a nonzero shift when more than half of the tested cycles improve and at least two earlier and two later cycles contribute. A zero estimate in both halves supports keeping the target. A single frame can indicate a direction but supplies no evidence about repeatability. The counts describe the reporting callsigns represented in the selected frames. Shared receiver biases, changing propagation, and correlated consecutive frames limit any inference about absolute frequency or future performance.

Both **Frequency adjustment recommendations** and **Transmission timeline** show the applied RF source for each period. Read **Period begins** to see the previous and new source, any change in manual correction or residual trim in ppm, and a coincident execution reboot. A new boot, recorded configuration change, or return to a previous setting starts a period within the same transmitter, band, and planned frequency. A refreshed estimate under the same settings stays in that period. **unrecorded** means the frame lacks source evidence. A transition from unrecorded to a named source identifies a change in available evidence. GPS-qualified time alone cannot identify the carrier correction. Missing calibration evidence withholds an actionable shift. For adjacent periods, each shared reporter contributes one median absolute error per period. The panel counts how many improved and shows the median reduction in Hz. No station setting is applied.

Each lane shows confirmed completions for one physical executor. A point uses observed start UTC only when independently qualified for that Pi and boot in `clock_qualification`. Otherwise a known scheduled UTC places it at the labeled scheduled slot. The undated list includes completions with neither timestamp, across all dates for the selected executors. Select a dated UTC or an undated source to inspect its physical key, retained WSPR state, monotonic timestamps, and publication bindings. Overlapping points can represent multiple frames. Counts in the table include all selected rows before the display limit. Failed, simulated, skipped, or contradicted executions contribute no points.

Delivery status shows the last central acceptance and flags a ten-minute lapse. Collection health aligns samples by the station clock and also displays central arrival time. A delayed upload can populate an earlier interval. A missing sample, uncertain clock, unknown loss extent, and a confirmed zero remaining in a bounded Pico Gap have different meanings. Historical Pico gaps retain their source scope and disputed flag. Optional wiring, journal, PC reporter, and sensor enrichment are outside the core service.

A Pico WSPR frame records the selected GPIO filter ID or the logical I²C expander byte (0–255). A zero byte is a verified selection. Use the wiring record for that station and date to identify the connected filter. An unused or unknown selector carries no hardware position.

Follow **Mode** in a completion table to inspect the receiver reports, attribution, and retrieval coverage in the [combined dashboard](combined.md).

## Verify an interruption and a restart

Record the Pi and collector boot IDs (`cat /proc/sys/kernel/random/boot_id`), native checkpoint, last central delivery, queue size, and free space. Agree on a restart deadline, queue-growth ceiling, and free-space floor. Keep the reader and forwarder running during a bounded interruption of the pilot ingest service. Arrange an independent timed restart of that service before stopping it.

Immediately before restoring ingestion, take a read-only inventory of the pending queue. Save this script as `inventory.py` and run it with read access to the queue. Redirect its output to a new file in a private directory. The single SQLite transaction binds each ID to the payload used to compute its wire digest.

```python
import hashlib
import json
import sqlite3
from datetime import datetime, timezone

db = sqlite3.connect("file:/var/lib/wsprry-history-forwarder/queue.sqlite?mode=ro", uri=True)
try:
    db.execute("BEGIN")
    (pi,) = db.execute("SELECT pi FROM identity").fetchone()
    print(json.dumps({"pi": pi, "utc": datetime.now(timezone.utc).isoformat(),
                      "checkpoints": dict(db.execute("SELECT lane, pos FROM checkpoint"))}))
    for ident, payload in db.execute("SELECT id, payload FROM queue ORDER BY seq"):
        record = json.loads(payload)
        print(json.dumps({"pi": pi, "id": ident, "digest": hashlib.sha256(payload).hexdigest(),
                          "kind": record["kind"], "lane": record["lane"], "position": record["position"]}))
finally:
    db.close()
```

On the collector, compare every inventoried triple with `wsprry_history.delivery(pi,id,digest)` and check `delivery_conflict` for those IDs. Read the station queue again and check that each acknowledged item has left. Report later arrivals separately. Record any loss marker, withheld item, missing acceptance, or conflicting digest as a replay gap.

For a missing frame, trace its native terminal position through the queue and the [delivery-to-timeline join](first-station.md#enroll-the-pi-from-setup). Count the particular physical key. Inspect collection health and coverage boundaries even if the queue is empty. After reboot, record the changed host boot ID, automatic service startup, producer store or stream identity, and durable checkpoint. Compare a fresh native completion with its central acceptance. Check reception scans and match publication separately for that cycle.

## Verify an isolated restore

Keep the database dump, independent comparison results, and acknowledgment receipts in private storage. From the source database, begin a `REPEATABLE READ READ ONLY` transaction and select `pg_export_snapshot()`. Keep that session open while recording authority, deliveries and conflicts, frame keys and terminal digests, report revisions, scan scopes and outcomes, and published associations. In a second session connected to the same database, use the exported snapshot for the dump.

```sh
pg_dump -Fc --snapshot="$snapshot" --exclude-table-data=wsprry_history.ingestion_fence \
  -f "$private_dir/pilot.dump" "$source_db"
```

Commit the read transaction after the dump finishes. Check the dump checksum at the off-host destination. Restore the verified off-host file into an empty database on an isolated PostgreSQL instance with the required roles, ingestion and polling stopped, and no route to the stations. Keep private keys, transfer tokens, and runtime fence files outside the dump. Set `PGHOST`, `PGPORT`, and `PGDATABASE` for the isolated instance. Before restore, check `SELECT current_database(), system_identifier FROM pg_control_system()` as its administrator, compare both values to the intended isolated target, and confirm the database is empty. Run `pg_restore --exit-on-error --single-transaction -d "$PGDATABASE" "$offhost_dump"`. Recheck the identity in the administration session, then compare the restored evidence and authority rows against the saved snapshot before changing their state.

With libpq still pointed to that isolated database, run `python -m wsprry_history.admin restore-hold "isolated rehearsal"`. Verify zero rows in `ingestion_fence`, zero enabled stations, zero unretired keys, and zero unsuspended grants. For each independently retained acknowledgment, run `python -m wsprry_history.admin reconcile "$receipt"` and inspect its reported missing count. A missing acknowledgment known to be in the snapshot fails the comparison. Identify later acknowledgments beyond the recovery point, and record unknown intervals between receipts. Keep the rehearsal isolated after review.

Measure database and relation growth over the observed workload, dump size, transfer time, and elapsed restore through verification. For the queue, use the smaller of ordinary queue headroom and disk space above the agreed reserve, divide by measured growth per hour, and cap the estimate at the oldest record's remaining lifetime. A short or quiet trial establishes only the interruption actually survived. Compare the age of the last verified copy with the recovery point objective and the measured restore time with the recovery time objective. Budget separately for WAL, maintenance, backup copies, restore space, and any service reactivation still to be exercised.
