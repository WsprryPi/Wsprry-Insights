# Install the collector

The qualified collector host is Ubuntu 24.04 arm64. The collector and the WsprryPi controller can run on separate machines. For example, a Windows controller can manage a Pi while the Pi forwards observations directly to the Ubuntu collector over HTTPS. Collector installers for Raspberry Pi OS, Windows, and macOS are deferred. The qualified station forwarder runs on 64-bit Raspberry Pi OS Bookworm and Trixie.

Use a dedicated Ubuntu 24.04 host with Python 3.12, the Python venv package, OpenSSL, systemd, and a local PostgreSQL 17 cluster. The database administrator creates the database and supplies its matching OS/database owner. That owner needs authority to create service logins and grant access. Use local peer authentication on the default Unix socket and port 5432. Provide a DNS name, its certificate chain, and the matching unencrypted private key. Keep the inputs root-owned and the key mode 0600. Grafana uses your existing PostgreSQL data source. The installer prints its package revision and the selected database.

Build both candidate installers from the reviewed Insights revision. The build prints their SHA-256 digests. Copy the collector artifact to the collector and verify its digest against the build record. Install from any directory. The example database is named `station_history`.

```sh
python3 packaging/build.py --revision HEAD --output /tmp/insights-packages
cd /tmp/insights-packages
sha256sum wsprry-history-collector-0.1.0.pyz
sudo python3 -I wsprry-history-collector-0.1.0.pyz \
  --database station_history --owner postgres --hostname collector.example.org \
  --chain /root/collector-chain.pem --key /root/collector-key.pem --activate-fresh
```

Use `--activate-fresh` to open admission during explicit initial setup. An existing database keeps its fence, administrative closure, and restore decisions. Supply `--wheelhouse /absolute/path` for an offline installation with the build and runtime wheels for the target Python and architecture. The installed interpreter is `/opt/wsprry-history/bin/python`. The ingestion service listens on HTTPS port 8443. Its credential sources are under `/etc/wsprry-history/credentials/`. Keep the fence, private key, and transfer tokens under the operator’s control.

```sh
systemctl status wsprry-history-ingest.service
systemctl is-enabled wsprry-history-poll.service
sudo -u postgres psql -d station_history -c 'TABLE wsprry_history.schema_version'
```

The reception poller starts disabled on a new collector. After approving the provider, callsigns, and schedule, use `sudo systemctl enable --now wsprry-history-poll.service`. Review its journal with `journalctl -u wsprry-history-poll`. Import the dashboard JSON files under `/usr/share/wsprry-history/grafana/` and select the Grafana data source with the `history_viewer` login. The package includes **Station reception map**, **Frequency adjustment recommendations**, **Transmission timeline**, **Transmission and reception**, **WSPR reception**, and **Frequency consensus**. Set **Station reception map** as the Grafana organization’s home dashboard under **Administration → General → Default preferences**. The installer grants access to the reception, transmission, combined, and frequency dashboard views. The Grafana administrator configures the connection and its authentication.

Back up the database and retain the independent authority records described in [Queue, replay, and recovery](transmission.md#queue-replay-and-recovery). To upgrade a packaged or documented manual installation, run the verified artifact with the same database, owner, hostname, and TLS inputs. The installer stages its runtime, checks permissions and schema compatibility, stops writers during migration, and retains poller enablement. A failed migration or activation identifies the candidate to retry. Keep affected writers stopped until the compatible installation succeeds. If the fence differs, follow the recovery procedure before opening admission.

Continue with [Enroll a station](transmission.md#enroll-a-station).
