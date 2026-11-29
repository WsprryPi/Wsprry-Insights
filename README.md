# Wsprry History

<img src="docs/_static/WsprryPi_Logo.png" alt="WsprryPi raspberry and waveform logo" width="144">

Wsprry History collects completed WSPR frames from native Pi and Pico transmitters, retrieves wspr.live spots, and reports matched, ambiguous, and unmatched receptions. The command-line collector runs on demand and stores its evidence in PostgreSQL.

## Run one slot

Start with the [operator manual](docs/index.md). Follow [Run one slot](docs/run-one-slot.md) to install the collector, capture station frames, and retrieve reception reports. [Read the report](docs/read-the-report.md) explains how to interpret the results, and [Collection coverage](docs/collection-coverage.md) covers replay, gaps, and corrected spots.

## Development

The [implementation plan](engineering/development/transmission-history-grafana-plan.md) defines the remaining work, including automatic polling, remote forwarding, and Grafana dashboards. The [implementation TODO](TODO.md) tracks each slice. See the [contribution guide](CONTRIBUTING.md) for collector verification and handbook builds, and the [MIT license](LICENSE) and [third-party notices](THIRD_PARTY_NOTICES.md) for redistribution.
