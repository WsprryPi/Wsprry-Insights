# Working on Wsprry Insights

Read the [project contract](CONTRACT.md) for ownership and the [engineering records](README.md#development) for producer revisions, acceptance evidence, and qualification limits. Keep operator guidance in the [manual](docs/index.md) and engineering evidence in `engineering/development/`.

Insights owns the collector, its PostgreSQL schema, and reception analysis. Use the producer interfaces and identities described in the [contract](CONTRACT.md). Preserve existing station data, unrelated working changes, and the distinction between hardware-free fixtures and station evidence.

For collector changes, follow the [verification instructions](CONTRIBUTING.md#verification). Use a disposable database and the pinned producer sources. Live upstream requests, station access, service deployment, and RF operation require separate scope.

When changing storage or data flow, review the [data dictionary](CONTRIBUTING.md#maintain-the-data-dictionary), operator manual, and engineering records together. Keep the overview and application relationships aligned with the code.
