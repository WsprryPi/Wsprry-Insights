# Wsprry Insights contract

Wsprry Insights is the sole initial consumer of the station observation interface. Additional consumers require separate scope and access authorization. The [operator manual](docs/index.md) documents the slot commands, scheduled reception collector, reception dashboard, station forwarding, completed-transmission timeline, and versioned frame-to-report associations, and read-only advisory frequency analysis. Insights can retain an analytical publication in its own database. Only the existing station workflow can apply a setting.

| Boundary | Owner and evidence |
| --- | --- |
| Transmission evidence | WsprryPi publishes its local executor’s observations through `read` and enrolled Pico receipts through `read_pico`. Each stream has its own checkpoint and identity rules. The pinned [producer handoff](https://github.com/WsprryPi/WsprryPi/blob/432d0b86c123f53f1db19a415611e9b1cfa75045/docs/development/history-observation/consumer-contract.md) defines both. |
| Consumer storage | Insights owns its database and the relationship between a physical frame, its source observations, and its reception reports. Replayed evidence preserves physical identity. |
| Reception | A public spot records a reported decode. Only supported transmitter evidence establishes a completion. An ambiguous match retains its candidates. The association record preserves pre-frequency support, source revisions, overlap, and reasons for withholding attribution. |
| Station authority | The collector reads approved observations. Transmission, scheduling, hardware control, and Pico enrollment stay with their existing owners. |

Station forwarding binds one credential to one enrolled Pi and explicitly granted Pico assignments. Central delivery IDs, source positions, receipt identities, and physical executions serve different purposes. Late contradictions withdraw the affected projection. The [transmission manual](docs/transmission.md) documents retention and authorization across replay, reassignment, and restore.

The bundled [schema](wsprry_history/contract-1.schema.json) follows the pinned producer. When changing the pin, review the producer’s semantic rules and fixtures, update attribution, and run both verification suites.
