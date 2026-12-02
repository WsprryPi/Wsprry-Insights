# Applied RF sources in transmission periods

## Producer inputs and rollout

The reviewed sources are WsprryPi `938c0ac0176a26dd247eff04d820e3305b744bfa` and WsprryPico `317df179b25871a510cc7a22c1a4cce828f23646`. Insights `5333c6a57fce2ac8e5b7c9dbfc0386ac468bd2e4` already includes the closed public schema and reader and admission validators for this pair. The bundled schema matched the Pi file byte for byte, the fixture corpus passed its SHA-256 check, and the descriptor matched the producer example. Native evidence is on the committed GPIO context. The Pico completion carries its own correction under the WSPR frame. The existing PostgreSQL views expose both by physical frame and terminal digest. This dashboard update uses the existing viewer grants and stored data. [Producer contract](https://github.com/WsprryPi/WsprryPi/blob/938c0ac0176a26dd247eff04d820e3305b744bfa/docs/development/history-observation/consumer-contract.md) · [Public completion examples](https://github.com/WsprryPi/WsprryPi/blob/938c0ac0176a26dd247eff04d820e3305b744bfa/docs/development/history-observation/correction-examples.json)

| Software combination | Observed result |
| --- | --- |
| Pre-extension Insights `78fe82f8617f783bdc99c4651980663362299258`, legacy producer | Both lanes entered a real predecessor spool and populated a predecessor database. |
| Pre-extension reader or central validator, extended native or Pico event | Both validators rejected the extensions, independently for each lane. |
| Compatible reader and collector, legacy or extended public records | Both forms passed the ordinary reader, persistent queue, and central admission paths. An inconsistent Pico manual value failed validation before checkpoint movement or database admission. |
| Pre-extension queue, compatible reader/forwarder and collector | An independently pending batch drained on first delivery. Reopening and retrying after a lost acknowledgment preserved original delivery IDs, payloads, and lane checkpoints. Previously committed frame keys, terminal bodies, digests, and linked receiver candidates matched across database initialization and replay. |

Upgrade the central collector and station reader before enabling extended producer publication. A compatible collector can receive queued legacy data during the rollout. Rolling back to the pre-extension reader prevents intake of new extended pages. Its central validator also rejects already queued extended events. Preserve the spool and resume with the compatible collector. Existing stations with the reader package pinned in WsprryPi `bced4f331ae68bc2f6a96c49baecc35840bd9b56` already have the required schema. Its station archive rebuilt to SHA-256 `b24582f8382e2c6c8e7a341b5867a3c723d91408ef2ccd54db7326b0cddb26bd`. The station archive contents for this reporting change differ only in the manifest revision.

The additional active dependency was Pico host CI’s Pi companion selection. Its earlier `00a24bb3` predates the native source and legacy receipt fix. The selected companion is now the Pi implementation SHA above. Pi’s Pico provenance already selects the reviewed Pico SHA. WsprryPi-Docs supplies handbook styling and has no runtime producer dependency. The qualification harness has a separate local migration that already selects the reviewed Pico SHA. Its operating qualification is outside this collector check.

## Hardware-free acceptance

The [transmission regression](../../tests/test_transmission.py) derives a chronology from the pinned native and Pico public examples. It assigns fixture identities, slots, frequencies, and reporting stations explicitly. Both shipped dashboards ran against the same disposable PostgreSQL 17 database. They returned identical rows, including these results.

| Case | Observed result |
| --- | --- |
| Refreshed host estimate | A stale estimate followed by a fresh estimate with a different applied ppm and observation time stayed in one two-frame period. |
| Equal-ppm source change within a boot | The next period began with “Recorded RF source: Host-clock estimate → Direct RP1 PPS”. |
| Source switch on reboot | One boundary reported “New execution boot · Recorded RF source: Direct RP1 PPS → Host-clock estimate”. |
| Pico manual → PPS | The boundary reported both sources and “Manual correction -0.125 ppm → Residual trim 0 ppm”. A subsequent effective-value refresh stayed in the PPS period. Changing trim to 0.25 ppm started another period. |
| Legacy and selection boundaries | Both lanes displayed **unrecorded** for absent source evidence. Different transmitters, bands, and planned frequencies kept separate histories. A narrowed UTC range restarted the comparison. The synthetic frame sharing the historical pilot cycle returned no field annotation. |
| Receiver evidence | The selected native frame had two reporters above center, with median +5 Hz. One reporter returned from the baseline frame at −20 Hz, yielding a +25 Hz signed shift and 15 Hz reduction in absolute offset. A third frame heard by the same reporter contributed to neither selected-frame statistic. |

The Pico UTC condition was checked separately at the producer because the public completion has no UTC-source field. Using the pinned host scheduler fixture in `tests/standalone_tests.cpp`, a test-only driver applied its existing 60-observation GPS qualification block to both direct-GPIO executions. It ran the manual case with −125 ppb and the PPS case with zero residual trim and a +20000 ppb estimate. Both executions passed the fixture’s active-GPS assertion, produced signed receipts, and consumed their matching acknowledgments. Their wire codes were `m18623` and `p1d4c0186a0`. The collector regression uses the corresponding public RF values and a synthetic common chronology. Neither the dashboard nor the public History evidence infers UTC qualification. The saved driver expects the pinned Pico source and its CMake build under the original scratch path. [GPS fixture driver](frequency-evidence/gps-fixture.py)

## Reproduction

With the disposable libpq settings in [CONTRIBUTING](../../CONTRIBUTING.md#verification), set `HISTORY_TEST_ADMIN_DSN=dbname=postgres` and `HISTORY_PI_SOURCE` to the reviewed Pi tree. Supply the reviewed Pico tree, the pre-RF Insights checkout above, and the prior retention checkout named in CI.

```sh
python -B -m unittest discover -s tests -p 'test_*.py' -v
python -B tests/station_cutover.py --rf "$PRE_RF_INSIGHTS"
python -B tests/station_cutover.py "$PRE_RETENTION_INSIGHTS"
python -B tests/spot_matching/verify.py --pi "$HISTORY_PI_SOURCE" --pico "$PICO_SOURCE"
python3 packaging/build.py --revision "$INSIGHTS_CANDIDATE" --output "$TEMP_PACKAGES"
make -C docs html SPHINXOPTS="-E -a -n -W --keep-going"
```

The local collector suite ran 100 tests with the database enabled. All 59 encoder and matching checks passed. Both cutovers passed. Archive inspection verified the schema and validators in both roles and the two shipped dashboards in the collector. The Python 3.11 handbook built with warnings treated as errors. These are software-fixture results. Station data, deployed services, RF operation, and live receiver polling were outside the run.
