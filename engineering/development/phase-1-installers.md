# Phase 1 installer qualification

## Candidate and targets

Build both version 0.1.0 archives with `python3 packaging/build.py --revision b684ba2e716ae9d7ed08b7f4c9748c4e9a09a7b6 --output /tmp/insights-packages`. Both carry the installed distribution name `wsprry-history`. Rebuild from this revision to reproduce the digests below. The station pin, build command, producer revision, and expected digest are in WsprryPi’s [candidate manifest](https://github.com/WsprryPi/WsprryPi/blob/f13eafe4f3e51cdcff5563504c82a48a35527e21/config/history-station.json).

| Input | SHA-256 |
| --- | --- |
| wsprry-history-collector-0.1.0.pyz | `418372d70484df7f41f48ddddf06fdd6a13bbd7e5eaed86a221a909f8a12d409` |
| wsprry-history-station-0.1.0.pyz | `e4c2495d3697c2ba1d117cc2ff4e24f3e219d6404e6520731b0ee36b40c55a41` |
| Ubuntu 24.04.5 arm64 cloud image, noble-server-cloudimg-arm64.img | `50e24e1fb79e89116e939d90aa7738f7af48c442fa1bc2510131e0b39c50348e` |
| Raspberry Pi OS Lite Bookworm 64-bit, 2026-11-30-raspios-bookworm-arm64-lite.img.xz | `c54650d5570e21d479c5b6a8f9a35c2843e0dbe6d9a271f766ffd9fea862a395` |

The Ubuntu arm64 guest used Python 3.12, PostgreSQL 17.12, local peer authentication, a dedicated database named `station_history`, and a separate `sentinel` database. The Raspberry Pi OS Bookworm guests used Python 3.11.2 and the Raspberry Pi 3 board model under QEMU. The producer binary reported `4.0.0-rc.1-HEAD+195c138e`. It was built with `BACKENDS=simulated ANCILLARY_GPIO=0` from the pinned WsprryPi revision. Fixtures supplied both source lanes and explicitly commissioned the synthetic Pico assignment. Private keys, transfer tokens, and guest disks are excluded from this record.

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
