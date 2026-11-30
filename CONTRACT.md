# Wsprry History contract

The [implementation plan](engineering/development/transmission-history-grafana-plan.md) governs consumer behavior. The [operator manual](docs/index.md) documents the slot commands, scheduled reception collector, and reception dashboard. The plan records acceptance criteria for later services and views.

| Boundary | Owner and evidence |
| --- | --- |
| Transmission evidence | WsprryPi publishes its local executor’s observations through `read` and enrolled Pico receipts through `read_pico`. Each stream has its own checkpoint and identity rules. The pinned [producer handoff](https://github.com/WsprryPi/WsprryPi/blob/195c138e57d239e1fab612511197f973b94d6be2/docs/development/history-observation/consumer-handoff.md) defines both. |
| Consumer storage | History owns its database and the relationship between a physical frame, its source observations, and its reception reports. Replayed evidence preserves physical identity. |
| Reception | A public spot records a reported decode. Only supported transmitter evidence establishes a completion. An ambiguous match retains its candidates. |
| Station authority | The collector reads approved observations. Transmission, scheduling, hardware control, and Pico enrollment stay with their existing owners. |

The bundled [schema](wsprry_history/contract-1.schema.json) follows the pinned producer. When changing the pin, review the producer’s semantic rules and fixtures, update attribution, and run both verification suites.
