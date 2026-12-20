# Wsprry Insights

Wsprry Insights collects completed WSPR frames from native Pi and Pico transmitters, retrieves wspr.live spots, and reports matched, ambiguous, and unmatched receptions. The PostgreSQL collector can also collect WD10 decodes for an enrolled transmitter and show each receiving station and receiver designator alongside ordinary spots. [WD10 collection and dashboard](docs/reception.md#collect-wd10-receiver-decodes)

Wsprry Insights uses the `wsprry-history` Python distribution, the `wsprry_history` module and PostgreSQL schema, and the `wsprry-history-*` service names. The project rename requires no database or service migration.

In Grafana, start with the [station reception map](docs/reception.md#station-reception-map). Choose a timespan or one completed frame and select a reporting callsign to inspect its individual reports.

[Published operator handbook](https://insightsdocs.wsprrypi.net/) · [Documentation nexus](https://docs.wsprrypi.net/)

## Run one slot

Start with the [operator manual](docs/index.md). Follow [Run one slot](docs/run-one-slot.md) to install the collector, capture station frames, and retrieve reception reports. [Read the report](docs/read-the-report.md) explains how to interpret the results, and [Collection coverage](docs/collection-coverage.md) covers replay, gaps, and corrected spots.

For spot collection without station frames, follow [Reception history](docs/reception.md) to enroll reporting identities, backfill a bounded period, and import the dashboard.

For automatic native Pi and Pico collection, see [Transmission collection and timeline](docs/transmission.md) for station enrollment, queue recovery, credential rotation, and the completed-only Grafana dashboard.

For linked transmission and reception, see [Link a transmission to receiver reports](docs/combined.md) to inspect individual reports for a completed frame, see how consistently reporters heard the station high or low, and compare the same reporters across a settings change.

For read-only apparent frequency diagnostics, see [Frequency consensus and manual settings](docs/frequency.md). The standard installation has no approved operating method for numerical suggestions.

## Development

Explore the [interactive data dictionary](https://wsprrypi.github.io/Wsprry-Insights/dictionary.html) for the collector schema and station SQLite stores. Select a table or view to inspect its columns and relationships. The linked commit identifies the source revision. See [dictionary maintenance](CONTRIBUTING.md#maintain-the-data-dictionary) for local builds and publishing.

The [project contract](CONTRACT.md) defines the collector’s scope. The engineering records document what was verified and which station qualification gates remain open.

- [Unattended native Pi field trial and recovery](engineering/development/phase-3-unattended-native-pi.md)
- [Data foundation and access verification](engineering/development/slice-a-data-foundation.md)
- [WD10 per-receiver fixture verification](engineering/development/wd10-reception.md)
- [Reception collection and dashboard](engineering/development/slice-b-reception.md)
- [Station forwarding and transmission timeline](engineering/development/slice-c-transmission.md)
- [Station installer, forwarding control, and upgrade verification](engineering/development/station-forwarding-control.md)
- [Station collector reassignment, credential isolation, and replay](engineering/development/station-destination.md)
- [Frame-to-report associations](engineering/development/slice-d-combined-view.md)
- [Frequency analysis and qualification limits](engineering/development/slice-e-frequency.md)

See the [contribution guide](CONTRIBUTING.md) for collector verification and handbook builds, and the [MIT license](LICENSE) and [third-party notices](THIRD_PARTY_NOTICES.md) for redistribution.
