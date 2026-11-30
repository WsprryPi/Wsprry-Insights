# Transmission collection and timeline

The station reader follows native Pi publications and the enrolled Pi’s Pico receipt store. Its forwarder saves eligible evidence locally and sends it to Insights over HTTPS. A station can continue collecting while central ingestion is offline. The [one-slot commands](run-one-slot.md) remain available for bounded, trusted-file backfill.

## Install and control the station forwarder

On 64-bit Raspberry Pi OS Bookworm, verify the station archive’s SHA-256 against its build record. Run the following as the local administrator from the directory containing that archive. A fresh install creates the dedicated accounts, runtime, and services with forwarding off. Use the same command for an unattended upgrade. It retains the saved preference, queue, credentials, and checkpoints. If adopting a manual installation with ambiguous intent, review its services and specify an explicit `--forwarding on` or `--forwarding off`. These flags also work for existing unattended callers.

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

The central database stores the token digest. Review `key-status` for rotation due at day 60, a warning with 14 days remaining, and expiry at 90 days. Use `admin rotate PI OLD_KEY_ID NEW_FILE` and transfer as above. The old token expires at the earlier of its original expiry and seven days after rotation. The first durable acceptance with the replacement also retires the old token. Before that acceptance, a trusted station administrator can run `python -m wsprry_history.provision rollback` while the old token is valid. After confirmation, run `python -m wsprry_history.provision confirm` on the station to remove the rollback file. Revoke a lost or suspect key with `admin revoke KEY_ID`, disable a station with `admin disable PI`, and record a suspect interval using `admin suspect KEY_ID FIRST_UTC UNTIL_UTC EVIDENCE`. Inspect `delivery_provenance` for affected IDs and receipts. Replace lost credentials by issuing fresh ones after revocation.

Monitor certificate expiry and the station clock. For private CA rollover, establish trust in both roots, switch the collector chain, verify a durable delivery from each station, and then remove the old root. If TLS, DNS, time, or credential validation fails, correct the configuration and restart the forwarder. Its persistent queue survives. Certificate checking and redirect rejection apply to every upload.

Before a Pico move, drain the former station where possible. Record its verified durable producer retirement, assignment, receipt-store incarnation, and last published position. Run `admin retire ASSIGNMENT POSITION EVIDENCE`. Independently verify commissioning at the destination, then run `admin commission` with the new binding. Use a new assignment for a return move. Update the reader allowlists on the affected stations and restart the readers. Withhold destination activation if retirement evidence is missing. Old authorized backlog may drain for seven days, through the closed numeric position in its original incarnation. A withheld record remains queued subject to ordinary age and explicit loss accounting.

## Queue, replay, and recovery

The forwarder owns `/var/lib/wsprry-history-forwarder/queue.sqlite`. Read `python -m wsprry_history.station status` as the forwarder with its configured groups. It reports each source checkpoint, pending count, physical bytes, pressure, and last durable success. Evidence and source progress commit together. A receipt into the Pi, a checkpoint in the station queue, and a central acceptance are three different events. Restart the forwarder to retry from its durable checkpoints. A database outage or rejected upload can delay delivery while capture continues. An invalid producer page holds its checkpoint. A changed stream, policy, or retained window records a boundary. Unknown loss can persist across reconnects.

The queue budgets 448 MiB for ordinary evidence within a 512 MiB total, allows for journal overhead, and preserves a 1 GiB ordinary free-space floor. At pressure it records affected ranges in the reserve. If a loss decision cannot commit, the checkpoint stays put. Status warns at 75% and becomes critical at 90% of total physical capacity. Evidence reaching seven days may be replaced by a durable loss marker. For backfill, use trusted captures only within their original station, assignment, and retention authority. Preserve native and Pico identities and their ordering. The pinned Pi trial store has 2,048 completion/Gap receipts per Pico. Continuous two-minute transmission reaches 2,160 in 72 hours. Reading does not free the store. Confirm remaining producer capacity before a bounded trial.

Back up PostgreSQL with `pg_dump -Fc --exclude-table-data=wsprry_history.ingestion_fence`. Keep grant, retirement, and revocation records independently of the backup. Save recent station acknowledgments with `python -m wsprry_history.station receipt` as the forwarder. An individual receipt covers its accepted batch IDs and content digests. For longer recovery coverage, keep external receipts or database WAL through the required recovery point. Insights keeps identity, conflict, publication, and receipt witnesses. When expiring raw evidence under an approved retention policy, stop writers, remove dependent raw origin rows, and retain the compact witnesses. The project does not automatically purge central data.

Restore into an isolated database with ingestion stopped. Run `admin restore-hold EVIDENCE` to invalidate restored keys, disable stations, suspend grants, and close the fence. Compare the independent authority records, queued and acknowledged evidence, and `admin reconcile RECEIPT_FILE` results. The review table records missing acknowledged IDs and uncertain extent. A matching last batch alone cannot establish completeness across the outage. Recover missing evidence only from authorized retained inputs and record unrecoverable coverage. Resume individually verified stations with `admin resume PI EVIDENCE`, confirm still-current assignments with `admin confirm-grant ASSIGNMENT EVIDENCE`, issue replacement keys, and activate a fresh fence. Replace the central runtime fence and restart ingestion only after the review. Recheck first deliveries and overdue stations.

## Read the timeline

Import the [Grafana dashboard](https://github.com/WsprryPi/Wsprry-Insights/blob/main/grafana/transmission.json), select the PostgreSQL data source, and set a UTC range. Use a dedicated viewer role with these grants.

```sql
GRANT USAGE ON SCHEMA wsprry_history TO history_viewer;
GRANT SELECT ON wsprry_history.transmission_timeline, wsprry_history.transmission_executor,
    wsprry_history.transmission_origin, wsprry_history.health_executor,
    wsprry_history.collection_health, wsprry_history.station_delivery_health,
    wsprry_history.pico_gap_coverage TO history_viewer;
```

Each lane shows confirmed completions for one physical executor. A point uses observed start UTC only when independently qualified for that Pi and boot in `clock_qualification`. Otherwise a known scheduled UTC places it at the labeled scheduled slot. The undated list includes completions with neither timestamp, across all dates for the selected executors. Select a dated UTC or an undated source to inspect its physical key, retained WSPR state, monotonic timestamps, and publication bindings. Overlapping points can represent multiple frames. Counts in the table include all selected rows before the display limit. Failed, simulated, skipped, or contradicted executions contribute no points.

Delivery status shows the last central acceptance and flags a ten-minute lapse. Collection health aligns samples by the station clock and also displays central arrival time. A delayed upload can populate an earlier interval. A missing sample, uncertain clock, unknown loss extent, and a confirmed zero remaining in a bounded Pico Gap have different meanings. Historical Pico gaps retain their source scope and disputed flag. Optional wiring, journal, PC reporter, and sensor enrichment are outside the core service.

Follow **Mode** in a completion table to inspect the receiver reports, attribution, and retrieval coverage in the [combined dashboard](combined.md).
