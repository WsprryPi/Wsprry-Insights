# Station forwarding control qualification

## WsprryPi integration pin

The station archive is `wsprry-history-station-0.1.0.pyz`, built from Insights revision `137e4795fe75d21ec7db5b1b307bb7bcc4908a27`. Its SHA-256 is `378bf486231bce91160a981a8628f4c5cbc3157d70a00dc7e0188c170d6d5bf1`. Two independent output directories produced byte-identical station archives. The compatible Pi producer revision is `195c138e57d239e1fab612511197f973b94d6be2`. The earlier Phase 1 station archive also has version 0.1.0, so use the revision and digest to identify this build.

```sh
python3 packaging/build.py --revision 137e4795fe75d21ec7db5b1b307bb7bcc4908a27 --output /tmp/insights-packages
sha256sum /tmp/insights-packages/wsprry-history-station-0.1.0.pyz
```

The local WsprryPi management process invokes `sudo -n /opt/wsprry-history/bin/python -I -m wsprry_history.station_control` with exactly one of `status`, `enable`, or `disable`. A successful request exits 0 with version 1 JSON. On a lost reply, read status and repeat the desired operation as needed. An absent interpreter or module, or an unrecognized response, leaves forwarding status unknown. The [operator guide](../../docs/transmission.md) gives the response fields, failure behavior and recovery commands.

## Fixtures and commands

The target was Raspberry Pi OS Lite Bookworm arm64 under QEMU with systemd 252 and Python 3.11.2. A clean guest and independent copies of the Phase 1 pending and enrolled guests exercised the delivered archive outside the checkout. The collector ran Ubuntu 24.04.5 LTS arm64, PostgreSQL 17.12 and HTTPS with a fixture CA. The enrolled station used a simulated Pi producer and an explicitly assigned fixture Pico. See the [Phase 1 qualification record](phase-1-installers.md) for the guest image digests and original station archive (`9373653331d9c9e52f68f3ed97f573b290647c32d5beb0621015e55d41befc0b`). These results cover hardware-free station behavior. Physical radios and the companion Setup UI require separate qualification.

Use a root shell on a disposable guest with an offline wheelhouse. The following are the install and control commands used with fixture-specific paths replaced.

```sh
cd /var/tmp
python3 -I wsprry-history-station-0.1.0.pyz --wheelhouse /path/to/wheels </dev/null
/opt/wsprry-history/bin/python -I -m wsprry_history.station_control status
/opt/wsprry-history/bin/python -I -m wsprry_history.station_control enable
/opt/wsprry-history/bin/python -I -m wsprry_history.station_control disable
systemctl show -p ActiveState -p UnitFileState -p NRestarts wsprry-history-reader wsprry-history-forwarder
```

## Acceptance results

**Clean Bookworm installation.** The guest had neither a station runtime nor station configuration. The archive ran with standard input closed and the forwarding flag omitted. Two status reads reported off, pending enrollment and no previous acknowledgment. Neither worker ran or created a queue. A guest reboot changed the boot ID from `ea343ce4-d483-482c-9b4e-bc91117f037a` to `80171881-a12d-451a-b0e7-91e13f0a411e`. Both workers remained inactive with zero restarts and the forwarder remained disabled. Repeated readback preserved file metadata and systemd state.

**Packaged upgrades on Bookworm.** On the pending station, the old archive with `--forwarding on` reported missing reader configuration, forwarder configuration and token. Installing the new archive without a flag kept the opt-in. Disable and re-enable worked before enrollment. Reboot changed the boot ID from `ead8032a-f9eb-4a9a-95b3-978137e748c9` to `43e24e50-f8d5-4fd1-82d7-5b8d2d74ebf8`. Boot enablement persisted, both workers stayed inactive with zero restarts, and no queue appeared. Two status calls returned the same JSON and preserved file metadata and service state.

**Offline data comparison.** The enrolled station used a fixed producer input and a stopped collector HTTPS service. The fixture captured ordered SQLite `(id, hex(payload))` pairs and each lane's `(pos, policy)`. The 24 queued observations had SHA-256 `3c8a1fc86007e251c0bd7a938ba630b88f1a7e6b35d4d5e187ce9089cd2184f8`. The native checkpoint digest was `33771e5fa07a19d3ad634f93afd58d9df34bb60dfa606918744c76bd0aeddffb` and the Pico checkpoint digest was `ef512cfb8698ab9ccf403d6add13eaf3b11969155867f64fb1924735cc306868`. The comparison also covered the reader configuration with its identities and assignments, forwarder configuration, CA, current token and pending rotation token. These matched after the populated upgrade, repeated disable and a guest reboot from `7ddbf1a1-accc-483c-840a-2c2a5c44e365` to `4c2efac3-63b9-46d8-8c00-111d589550ca`. Explicitly starting the forwarder while off left both workers inactive.

**Re-enable and delivery.** The final archive also upgraded the Phase 1 station directly from saved off and from saved on with deliberately stopped workers. The latter kept boot enabled and both workers inactive. Two subsequent enable requests left both workers active and the transmitter PID unchanged. During this second exercise the workers added one periodic health report per lane. A read-only comparison verified the original 24 IDs and canonical payload bytes against the captured batch, recovered its original ordered digest, and checked both lane checkpoints and protected files. All 24 original IDs appeared in the collector after HTTPS resumed. Replaying the exact captured batch over verified TLS returned 24 accepted results. Grouping `wsprry_history.delivery` by ID for the fixture Pi returned the same 24 groups, with one row in each, before and after replay. A read-only station query found zero original IDs left in the queue.

**Local control.** On the clean Bookworm guest, the archive was moved out of the installation directory and the caller ran in a separate network namespace with no default route. The installed interface completed status, enable twice, disable twice, and re-enable. An unsupported operation exited 2. The [packaged station fixture](../../tests/packaged_station.sh) installs the documented manual baseline, protects its SQLite queue and both credentials, removes one unit to create ambiguous intent, and checks that refusal preserves the installation. Restoring that unit permits adoption with the original disabled preference. Both explicit legacy flags work. The fixture also checks a missing token, an invalid forwarder configuration, opt-out with invalid inputs, an unauthorized caller, an installation hold, and a conflicting credential operation. File comparisons cover the spool with both checkpoints, both JSON files, and both tokens.

**Provisioning gates on Bookworm.** With forwarding off, credential rollback and verified receipt both succeeded while both workers stayed inactive. An explicit dependency start also respected opt-out. Installing an administrator override outside the accepted set caused enable to return `unit_conflict` and preserve the off choice and inactive workers. After removing the override and temporarily withholding only the token, enable saved an opt-in and named the missing token. Receiving the valid credential over the existing provisioning path started both workers. A further no-choice install retained their active state, service account IDs and groups, assignments, trust and both credential fingerprints. The simulated transmitter kept its PID throughout these changes.

The interruption test terminates a control immediately after it saves the opt-in marker. Status then reports the saved choice as on with boot still disabled. Repeating enable restores boot enablement and reports pending enrollment. A separate test interrupts an actual no-choice upgrade after it stops the station workers, with a disable request waiting on the installer's lock. That request reports `installation_incomplete`. Retrying the same archive without a forwarding flag recovers the original opt-in and enabled boot state. The protected fixture files match at the end. The [source-revision CI run](https://github.com/WsprryPi/Wsprry-Insights/actions/runs/46452886398) passed the packaged station, station service, both collector installer scenarios and the PostgreSQL suite. The [strict handbook build](https://github.com/WsprryPi/Wsprry-Insights/actions/runs/46452892297) passed.

The local PostgreSQL 17 fixture passed all 81 tests with zero skips. The pinned Pi and Pico encoder and replay suite passed all 59 checks. The local handbook build passed with `-E -a -n -W --keep-going`. The [verification commands and producer revisions](../../CONTRIBUTING.md#verification) reproduce these checks.

## Assessment and repairs

Review of the interruption sequence found that an install could release its hold before the worker boot configuration was ready. The installer now holds activation until it has saved the choice and applied boot settings. Credential operations also honor the pending journal and hold. A subsequent review addressed permissive caller umasks, an old interpreter waiting across a runtime replacement, a read racing creation of the first post-reboot lock, and service definitions or overrides that changed since installation. The installed enable path checks the recorded units, loaded definitions and allowed drop-ins. Repeated enable with a permissive umask and the interruption cases run in the packaged fixture.

## Station removal

Run `python3 -B -m unittest discover -s tests -p test_station_removal.py` for the removal contract. The separate `packaging/install/remove_station.py` previews by default. Require disabled forwarding and stopped workers before applying removal. Preserve the station account, credentials, queue, and collector. The shared-host fixture checks refusal with forwarding enabled or changed unit contents, repeat removal, unchanged WsprryPi process identity, and reinstall with forwarding disabled.
