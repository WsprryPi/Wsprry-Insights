# Transmission collection and timeline

The station reader follows native Pi publications and the enrolled Pi’s Pico receipt store. Its forwarder saves eligible evidence locally and sends it to Insights over HTTPS. A station can continue collecting while central ingestion is offline. The [one-slot commands](run-one-slot.md) remain available for bounded, trusted-file backfill.

## Enroll a station

Use the verified producer identities, assignment, and epoch from the station owner. The packaged service profile was tested on Ubuntu 24.04 with systemd. Installation on a station requires the owner’s approval and qualification of that OS, storage, identity configuration, and certificate trust. The pinned observation service must already be available. Insights has no transmitter, USB, pairing, or journal duties.

1. On the central host install the checkout with `python -m venv /opt/wsprry-history` and `/opt/wsprry-history/bin/pip install '.[server]'`. Set libpq to the intended database and run `python -m wsprry_history init` as its owner. The packaged ingestion unit selects the database `wsprry_history` and uses local PostgreSQL peer authentication.
2. Create the central non-login OS account and matching PostgreSQL login role `wsprry-history-ingest`. Grant its service privileges with `psql -v ON_ERROR_STOP=1 -f packaging/systemd/ingest-grants.sql`. Install the ingestion unit from the checkout. Use a root-owned `/etc/wsprry-history` directory and a root-only `credentials/` subdirectory (0700). Install the collector certificate chain at `server-chain.pem` and the server key at `credentials/server-key` (0600). Use a DNS name covered by the certificate. The unit serves HTTPS on port 8443.
3. Run the following commands using the installed Python, the database owner, and a private transfer directory. Substitute evidence references for the administrator’s verified records. Install the new fence at `/etc/wsprry-history/credentials/fence` with root ownership and mode 0600. Load the systemd units and start ingestion. The fence file and transfer tokens belong outside routine backups.

```sh
python -m wsprry_history.admin enroll "$pi" "$station_label" "$enrollment_evidence"
python -m wsprry_history.admin commission "$pi" "$pico" "$assignment" "$epoch" "$commission_evidence"
python -m wsprry_history.admin activate "$private_dir/fence"
python -m wsprry_history.admin issue "$pi" "$private_dir/token"
```

4. On the station, install Insights in the same virtualenv path. Apply `systemd-sysusers` to the absolute path of `packaging/systemd/wsprry-history.sysusers` and install the reader and forwarder service files. Verify exact local system accounts and group memberships against the producer contract. The producer admits the reader over its root-owned observation endpoint. The reader accepts only the forwarder’s kernel UID at its own socket. Only the forwarder sees its systemd token and persistent queue. Keep journal groups, sudo, GPIO, serial, and backend service groups off both accounts.
5. Create the same protected configuration directories on the station. Install `reader.json` and `forwarder.json` as root, writable only by root. Reader configuration has the shape `{"pi":"<32 lowercase hex>","assignments":[{"pico":"<32 lowercase hex>","assignment":"<32 lowercase hex>","epoch":"1"}]}`. An empty assignments array enables native collection with Pico payloads excluded. Forwarder configuration has the shape `{"pi":"<same Pi ID>","endpoint":"https://collector.example.org:8443","ca":null}`. A null CA selects system trust. For a private CA, provision the verified trust bundle out of band as `/etc/wsprry-history/collector-ca.pem` and put that exact path in the `ca` field.
6. Verify the station SSH host key independently and record it in a dedicated known-hosts file. The authorized transfer administrator needs permission to run the fixed root receiver. Run `systemctl daemon-reload` on the station. Transfer the token on standard input using the command below. The receiver verifies collector TLS before replacing the token (0600), syncs the file and directory, and restarts the forwarder. Its unit starts the reader as a dependency.

```sh
python -m wsprry_history.provision send "$ssh_destination" "$private_dir/token" --known-hosts "$verified_hosts"
python -m wsprry_history.admin key-status "$pi"
```

Confirm a durable first delivery centrally and remove the temporary transfer files from both hosts. Preserve the installed root credential sources. Enable the installed services at boot when the deployment owner is ready. The disposable [systemd fixture](https://github.com/WsprryPi/Wsprry-Insights/blob/main/tests/systemd_fixture.sh) demonstrates the host-specific steps on a synthetic station.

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
