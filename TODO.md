# Wsprry History implementation TODO

Follow the [governing implementation plan](engineering/development/transmission-history-grafana-plan.md#implementation-slices-and-acceptance-criteria) in order. Wsprry History is the sole initial consumer of the station observation interface. Additional consumers require separate scope and access authorization.

▧ indicates an open slice, ⏳ indicates work in progress, and ✅ indicates that the full slice has met its acceptance criteria. Each acceptance record distinguishes software-fixture evidence from station qualification. Each slice requires separate implementation authorization, and deployment requires its own authorization.

1. ✅ **Slice A. Data foundation and access verification.** [Implementation prompt](engineering/development/implementation-prompts/a-data-foundation.md) · [Acceptance and B/C handoff](engineering/development/slice-a-data-foundation.md)
2. ✅ **Slice B. Spot collector and reception dashboard.** [Implementation prompt](engineering/development/implementation-prompts/b-spot-collector.md) · [Acceptance and D handoff](engineering/development/slice-b-reception.md)
3. ✅ **Slice C. Pi/Pico transmission collection and timeline.** [Implementation prompt](engineering/development/implementation-prompts/c-transmission-collection.md) · [Acceptance and D handoff](engineering/development/slice-c-transmission.md)
4. ✅ **Slice D. Combined transmission/reception view.** [Implementation prompt](engineering/development/implementation-prompts/d-combined-view.md) · [Acceptance and E handoff](engineering/development/slice-d-combined-view.md)
5. ✅ **Slice E. Advisory frequency-consensus calibration.** [Implementation prompt](engineering/development/implementation-prompts/e-frequency-advice.md) · [Acceptance and qualification limits](engineering/development/slice-e-frequency.md)
