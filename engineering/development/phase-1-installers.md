# Phase 1 installer qualification

## Candidate and targets

Build both version 0.1.0 archives with `python3 packaging/build.py --revision 816663c74b191a41235404d36fc4ae7a24e24f53 --output /tmp/insights-packages`. Both carry the installed distribution name `wsprry-history`. Rebuild from this revision to reproduce the digests below. The station pin, build command, producer revision, and expected digest are in WsprryPi’s [candidate manifest](https://github.com/WsprryPi/WsprryPi/blob/de259776c072d23e7158cdd7a1c684e4f290dc43/config/history-station.json).

| Input | SHA-256 |
| --- | --- |
| wsprry-history-collector-0.1.0.pyz | `d5f6c418919f57a35cbe3162d59aa57574865052818c845de14a3489420636d4` |
| wsprry-history-station-0.1.0.pyz | `9373653331d9c9e52f68f3ed97f573b290647c32d5beb0621015e55d41befc0b` |
| Ubuntu 24.04.5 arm64 cloud image, noble-server-cloudimg-arm64.img | `50e24e1fb79e89116e939d90aa7738f7af48c442fa1bc2510131e0b39c50348e` |
| Raspberry Pi OS Lite Bookworm 64-bit, 2026-11-30-raspios-bookworm-arm64-lite.img.xz | `c54650d5570e21d479c5b6a8f9a35c2843e0dbe6d9a271f766ffd9fea862a395` |

The Ubuntu arm64 guest used kernel 6.8.0-147-generic, systemd 255, Python 3.12.3, Gunicorn 27.0.1, PostgreSQL 17.12, local peer authentication, a dedicated database named `station_history`, and a separate `sentinel` database. The Raspberry Pi OS Bookworm guests used kernel 6.12.115+rpt-rpi-v8, systemd 252, Python 3.11.2, and the Raspberry Pi 3 board model under QEMU. The producer binary reported `4.0.0-rc.1-HEAD+195c138e`. It was built with `BACKENDS=simulated ANCILLARY_GPIO=0` from the pinned WsprryPi revision. Fixtures supplied both source lanes and explicitly commissioned the synthetic Pico assignment. Private keys, transfer tokens, and guest disks are excluded from this record.

The pre-installer schema was already v6. Its six migrations cover the data foundation, reception, transmission, association of frames with reception reports, frequency analysis, and stable-cohort frequency trends. Phase 1 exercises this existing sequence against a populated v3 fixture and a current database. [Pre-installer initializer](https://github.com/WsprryPi/Wsprry-Insights/blob/eeda81313e18b85a0df99af7391db1dd88310b5a/wsprry_history/storage.py#L32-L67)

## Repeatable checks

- Run `python -B tests/spot_matching/verify.py --pi /path/to/pinned-pi --pico /path/to/pinned-pico` using the two [verification revisions](../../CONTRIBUTING.md#verification). All 59 encoder and replay checks passed.
- Set the disposable PostgreSQL connection, `HISTORY_PI_SOURCE`, and `HISTORY_TEST_ADMIN_DSN=dbname=postgres`. Run `python -B -m unittest discover -s tests -p 'test_*.py' -v`. All 81 tests passed, with zero skips. The worker-role test runs retrieval and reconciliation and exercises denied enrollment, credential-table, and migration operations.
- The [collector job](../../tests/packaged_collector.sh) installs to a nondefault database and checks dashboard files, fence authority, restore hold, incompatible schema refusal, and the sentinel. The [manual collector upgrade](../../tests/packaged_collector_upgrade.sh) installs a pre-package virtual environment, loads a populated v3 schema, and interrupts the delivered installer after staging and again after v6 commits. It checks the service start guard, the original enablement, ordered evidence and publication rows, enrolled keys, TLS, and fence fingerprints on retry and rerun.
- The [manual station job](../../tests/packaged_station.sh) creates both documented service identities, two checkpoints, an outstanding SQLite queue, a current token, and a pending rotation token using the pre-package baseline `eeda81313e18b85a0df99af7391db1dd88310b5a`. It compares the database and file SHA-256 values after two installs, then exercises both provisioning gates. The original [service fixture](../../tests/systemd_fixture.sh) exercises the protected producer endpoint on a systemd runner.
- Build both manuals with `make -C docs html SPHINXOPTS="-E -a -n -W --keep-going"`. Both strict builds passed. The rendered collector guide resolves to `transmission.html#enroll-a-station` and that section exists. The rendered WsprryPi guide links to the same heading in Insights’ canonical transmission manual.

## Target observations

The unenrolled station reported missing reader configuration, forwarder configuration, and token. The forwarder remained enabled. A real guest reboot preserved pending status, an absent queue, and zero automatic restarts. Adding the two JSON files without the private CA or token produced a status naming those two remaining inputs. Starting the forwarder in that state left both workers inactive and the queue absent.

The backend process used `/usr/local/bin/wsprrypi -J --state-directory /var/lib/wsprrypi/application-state --no-web --history-observation`. A reader request against the protected observation socket recovered the producer's identity for explicit enrollment. A substituted archive failed the SHA-256 check. A valid collector archive presented under a station manifest with its correct digest failed the role/version check. Both refusals preserved the existing backend configuration.

## Assessment findings and repairs

The first installation and CI passes exposed a missing service-account command path, systemd lookup of an unloaded backend unit, and a bootstrap fixture attempting to lock a system-wide file as an unprivileged user. Corrections were exercised through the restricted PostgreSQL login, systemd’s loaded and running command, and the unprivileged bootstrap suite. A subsequent review corrected opt-out with a later administrator-owned backend command. The Ubuntu guest also exposed grant files inheriting a private caller umask during archive extraction. The installer now explicitly sets permissions while extracting into its private staging directory, and the clean collector fixture runs with umask 077.

The complete Bookworm guide exposed an unattended UTC timezone prompt and a precompiled-binary dependency check which omitted the producer’s SQLite library and platform loader. The fixes retain unattended timezone settings and admit the verified SQLite ABI and architecture-specific loader. A runtime journal check also found Gunicorn attempting to create a home-directory control socket for the restricted ingest identity. The candidate disables this unused interface and declares the compatible Gunicorn minimum.

## Guide and service walkthroughs

On Ubuntu, run the [collector guide](../../docs/install-collector.md) command from outside the checkout with `--database station_history --owner postgres --hostname collector.fixture --activate-fresh`, root-owned fixture TLS files, and an arm64 wheelhouse. HTTPS ingestion started, schema versions 1 through 6 appeared in the selected database, and `to_regnamespace('wsprry_history') IS NULL` stayed true in the sentinel. The poller began disabled. With a loopback-only systemd network namespace and a local HTTP provider, both the ordinary and extended reception scans completed with one row. Reconciliation published a match run. Killing the poller’s main process produced a new active process and `NRestarts=1`. The installer also correctly refused a test-only service override that changed provider execution. The fixture removed that override before testing upgrades.

On a second fresh Bookworm guest, run the normal transmitter installer with `--no-web --binary-source local --binary-path /home/testoperator/wsprrypi` and the pinned, simulated-only producer. The opt-in dry run finished without creating the station configuration. The default install finished with its stock backend command and no Insights files. Repeating the installer with `HISTORY_STATION_ARTIFACT` and `--forward-station-history` installed the final station archive and reached **installed, awaiting enrollment**. A guest reboot changed the boot ID from `8263164f-8543-49ad-be7a-b20ac88ee22f` to `11848bc0-ed98-4ace-879d-e105bbc109da`. The running command passed the argument check, the socket existed, the forwarder was enabled, both workers remained inactive with zero restarts, and no queue was created.

The enrolled Bookworm guest used the [verified SSH transfer procedure](../../docs/transmission.md#enroll-a-station). An unrelated CA failed certificate-chain verification. Connecting by an IP address absent from the certificate failed hostname verification. Neither failure installed a token. After verified TLS and SSH transfer of an unissued fixture credential, the worker logged delivery pending and an authenticated test request received HTTP 403. Transferring the issued credential started both services, retained the prior token for rotation, and produced three initial durable acceptances in the selected database.

With HTTPS stopped and source writers quiesced, the fixture fed its native and explicitly assigned Pico pages through `handoff.read_page` and `Spool.save` as the forwarder account. The resulting queue held 22 records. The SHA-256 of ordered IDs and payloads was `c1c70444a021cdbe2a05fc9e4bd258f0e9b1bd3b7170add2d436614a75ed3eb2`. Native and Pico checkpoint digests were `ca998c7b64fca5338a6799eebb5573a3c9d4063466be7594e613906197b89141` and `ef512cfb8698ab9ccf403d6add13eaf3b11969155867f64fb1924735cc306868`. Both comparisons matched after upgrade to the candidate and again after a second install. The current token, pending rotation token, trust, and both configuration files also matched. An ordinary Pi installer rerun reused the cached artifact and retained the saved opt-in, custom command arguments, and running process arguments.

## Reboot and replay

The enrolled station reboot changed its boot ID from `9db117ea-f81d-43d2-9fbb-8dedfcdba39f` to `7feb4a39-515e-4ba2-ae91-ae3c2fd0ba22`. Its reader, forwarder, and backend started. The producer socket was owned by `root:wsprry-history-observe` with mode 0660. With the collector still stopped, a read-only comparison found every original ID and payload in SQLite. On the collector, two installations preserved the previously selected poller enablement, the stopped writer, the sentinel database, role memberships, table grants, and the ordered contents of the evidence and authority tables.

The collector reboot changed its boot ID from `20bf1ae7-ddcf-46e5-9d7c-a8bea476c9e3` to `56b5a351-08c4-4bd4-99db-6edd8f91da5e`. The enabled HTTPS service started with the same fence, TLS key, and certificate fingerprints. The operator-disabled poller stayed disabled. After verified TLS connectivity resumed, all **22 of 22** original IDs appeared once in the selected database. Reposting the identical batch returned 22 accepted results and the same 22 single database rows. The station acknowledged and removed all 22 queued IDs.

The independent [manual collector upgrade](https://github.com/WsprryPi/Wsprry-Insights/actions/runs/46433160915) preserved seven frame-evidence rows, five receipts, 18 publication bindings, one spot, one station, and its credential record across v3 to v6, two interruption points, and a current-schema rerun. It compared full ordered rows and protected-file digests.

An interruption between removing WsprryPi’s managed drop-in and reloading systemd left an obsolete path in systemd’s loaded configuration. Retrying on the affected fixture initially failed. The corrected Pi installer recognizes the absent managed file and completes the reload while retaining administrator-owned files. After retry and a further reboot (`7feb4a39-515e-4ba2-ae91-ae3c2fd0ba22` to `e2cddfbc-dd50-42e2-b7ff-7f820804979a`), status reported **installed, forwarding off**. The reader and forwarder were inactive, the forwarder was disabled, the producer’s running command passed its argument check, and hashes of SQLite, both JSON configurations, the CA, and both tokens matched their pre-opt-out values. An explicit forwarder restart also respected the off choice.

After replay, a further collector installation compared ordered table contents and grants before and after with ingestion stopped. The populated fixture retained these counts.

| Stored evidence | Before | After |
| --- | ---: | ---: |
| Frame evidence | 7 | 7 |
| Receipts | 5 | 5 |
| Publication bindings | 14 | 14 |
| All deliveries, including the tracked outage batch | 35 | 35 |
| Ordinary reception revisions | 1 | 1 |
| Extended reception revisions | 1 | 1 |

The actual HTTPS listener also passed `openssl s_client -verify_hostname collector.fixture -verify_return_error` with the fixture CA after reboot. The final service journal contained no control-socket error.

On the populated Ubuntu guest, the final authority checks exercised a mismatch between the database and file fences, administrative closure, and a restore hold. Installer reruns kept ingestion closed in all three cases. Adding a synthetic future schema version (900) caused the installer to refuse the upgrade during preflight. Removing that fixture entry and retrying at v6 preserved the closed state.

On the second Bookworm guest, the final WsprryPi installer, manifest, and helper files matched the pushed source by SHA-256. The normal installer completed explicit opt-out and a subsequent unattended reinstall without a local artifact argument. Both ended with forwarding off. The final assessment found no further issues in the exercised upgrade, recovery, and reboot paths. The [WsprryPi CI run](https://github.com/WsprryPi/WsprryPi/actions/runs/46434171791) and [transmitter handbook build](https://github.com/WsprryPi/WsprryPi-Docs/actions/runs/46429141711) cover the companion changes.
