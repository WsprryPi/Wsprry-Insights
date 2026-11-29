# Working on Wsprry History

Read the [governing plan](docs/development/transmission-history-grafana-plan.md) for scope, producer pins, and acceptance criteria. The [README](README.md) describes the commands in this checkout. Keep documentation clear about which features run today and which belong to a later slice.

History owns the collector, its PostgreSQL schema, and reception analysis. Use the producer interfaces and identities described in the [contract](CONTRACT.md). Preserve existing station data, unrelated working changes, and the distinction between hardware-free fixtures and station evidence.

For collector changes, follow the [verification instructions](CONTRIBUTING.md#verification). Use a disposable database and the pinned producer sources. Live upstream requests, station access, service deployment, and RF operation require separate scope.
