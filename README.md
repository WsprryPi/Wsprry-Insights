# Wsprry History

Wsprry History collects completed WSPR frames from native Pi and Pico transmitters, retrieves wspr.live spots, and reports matched, ambiguous, and unmatched receptions. The PostgreSQL collector also polls enrolled callsigns and dated SigMonD receivers for a reception-only Grafana dashboard.

## Run one slot

Start with the [operator manual](docs/index.md). Follow [Run one slot](docs/run-one-slot.md) to install the collector, capture station frames, and retrieve reception reports. [Read the report](docs/read-the-report.md) explains how to interpret the results, and [Collection coverage](docs/collection-coverage.md) covers replay, gaps, and corrected spots.

For spot collection without station frames, follow [Reception history](docs/reception.md) to enroll reporting identities, backfill a bounded period, and import the dashboard.

For automatic native Pi and Pico collection, see [Transmission collection and timeline](docs/transmission.md) for station enrollment, queue recovery, credential rotation, and the completed-only Grafana dashboard.

For linked transmission and reception, see [Link a transmission to receiver reports](docs/combined.md) to reconcile stored evidence and inspect the receivers for one completed frame.

For read-only apparent frequency diagnostics, see [Frequency consensus and manual settings](docs/frequency.md). The standard installation has no approved operating method for numerical suggestions.

## Development

The [implementation plan](engineering/development/transmission-history-grafana-plan.md) defines scope, acceptance criteria, and operational qualification gates. The [implementation TODO](TODO.md) tracks each slice. See the [contribution guide](CONTRIBUTING.md) for collector verification and handbook builds, and the [MIT license](LICENSE) and [third-party notices](THIRD_PARTY_NOTICES.md) for redistribution.
