# Wsprry Insights Alpha Release Roadmap

Implementation slices A through E established the collector, station forwarding, frame-to-report matching, dashboards, and frequency analysis using hardware-free fixtures. This roadmap covers the remaining work to put native Pi history in an operator’s hands. Milestones 1–4 lead to the first alpha. Each milestone includes operator documentation and an observable completion criterion. [Implementation records](README.md#development) · [Operator manual](docs/index.md)

Track implementation status in the [short-form TODO list](TODO.md).

## Collector platforms

Ubuntu is the current development and qualification target. A collector can run on a separate host from the WsprryPi controller. Each enrolled station forwards observations directly to the collector over HTTPS.

| Collector OS | Qualification status |
| --- | --- |
| Ubuntu | Phase 1 verified Ubuntu 24.04 arm64 with PostgreSQL 17. The controller’s Ubuntu 26.04 arm64 profile remains untested for the collector. |
| Raspberry Pi OS | Deferred for the collector. The station forwarder supports arm64 Bookworm and Trixie. Phase 1 verified the Bookworm installer. Phase 2 verified the Trixie upgrade, Setup enablement, and first durable delivery. |
| Windows | Deferred for the collector. The controller profile is Windows 11 x64. |
| macOS | Deferred for the collector. The controller profile is macOS 27 on Apple silicon. |

The deferred collector platforms can be revisited independently of the native Pi alpha milestones. [Phase 1 qualification record](https://github.com/WsprryPi/Wsprry-Insights/blob/14c9425c3806ecc9545e7c60c6c53836f494d3fb/engineering/development/phase-1-installers.md) · [Controller host profiles](https://github.com/WsprryPi/WsprryPi-Docs/blob/10aba7132f99b19436579d3af7df7cc36435f6ff/docs/Install/controller.md#select-a-bundle)

## First Alpha — Native Pi History

### 1. Package the collector and station installers

**Status** ✅ Complete. [Installer qualification and upgrade evidence](engineering/development/phase-1-installers.md)

- Wsprry Insights owns the collector installer. It initializes or upgrades the selected PostgreSQL database, provisions service roles, configures HTTPS ingestion, installs the reception poller as a supervised service, and supplies Grafana dashboards and viewer grants.
- Wsprry Insights also owns the versioned station package containing the reader, forwarder, service accounts, systemd units, and persistent queue setup. A fresh station installation defaults to forwarding off. An ordinary upgrade preserves the saved preference, credentials, checkpoints, and queued observations. An attached Pico uses its enrolled Pi’s reader and forwarder.
- After installation, select each participating Pi and review its HTTPS collector destination. The station can save the destination while enrollment is pending. Provision trust and a station-bound credential through the protected transfer procedure. Enabling or disabling forwarding is a separate operator decision.
- WsprryPi owns **Setup → Wsprry Insights**, the producer’s `--history-observation` option, and any safe transmitter restart. Insights supplies the local station commands that Setup invokes. [Install the collector](docs/install-collector.md) · [Station control and enrollment](docs/transmission.md#change-a-stations-collector)

**Completion criterion.** Verify clean installation, rerun, upgrade, and reboot on the target OS. Confirm that the station reports its enrollment state and that upgrades preserve existing Insights data, credentials, and queued observations.

### 2. Prove one native Pi and one UTC slot

**Status** ✅ Complete. The native 20 m frame counted once in the timeline and slot report before import and after each of two identical imports. The closed-slot lookup returned zero candidate reports for the frame. [Pilot evidence](engineering/development/phase-2-first-station.md) · [First station quickstart](docs/first-station.md)

- Add Insights to a working native Pi that has never forwarded to Insights. Begin in **Setup → Wsprry Insights** on a build containing the [verified WsprryPi route repair](engineering/development/station-destination.md#wsprrypi-setup-verification). Install or upgrade the station package if needed, then use Setup to review the collector destination and enable forwarding after protected enrollment. Verify running producer observation and a fresh durable delivery at that collector. [Station archive and qualification](engineering/development/station-destination.md)
- Use one known native WSPR completion on one band. With permission for a bounded wspr.live query, retrieve its slot and inspect the frame, candidate decodes, and retrieval status. Independently import a trusted capture of the same slot and replay it.
- Use the pilot to write a **First station** quickstart. Show what the operator sees at enrollment, first delivery, and first report, including how to distinguish a successful search with zero reports from a failed or incomplete search. [Run one slot](docs/run-one-slot.md) · [Read the report](docs/read-the-report.md)

**Completion criterion.** The operator can identify the physical frame, see which reports were collected for it, and verify that forwarder delivery and capture replay count the same completion once.

### 3. Run native Pi history unattended

**Status** ⏳ In progress. **Part A ✅ Complete.** The closed pilot verified unattended polling and dashboards, replay of all 13 queued deliveries, automatic restart on both hosts, credential rotation, and two isolated off-host restores. **Part B ▧ Deferred until the operator’s on-air run.** Align those Pi completions with receiver reports, then select and independently validate the receiver-specific matching tolerance. [Pilot trial record](engineering/development/phase-3-unattended-native-pi.md)

[Phase 3 implementation plan](engineering/plans/phase-3-unattended-native-pi.md)

- Confirm provider permission, intended dashboard audience, shared request quota, and live field conventions. Enroll dated callsigns and bands, enable polling and reconciliation, and connect the reception, transmission, and combined dashboards. Add direct SigMonD collection when access and its dated receiver roster are confirmed.
- Qualify the matching tolerance for the feed, receiver, band, and date used in the pilot. The default ±5 Hz window has fixture evidence. Verify the dashboard distinguishes a match, ambiguity, incomplete retrieval, and a completed search with zero candidates.
- Interrupt the collector, queue station observations, restore connectivity, and verify replay. Exercise reboot, credential rotation, and restoration of an off-host backup into an isolated database. Use observed database and queue growth to set storage and recovery targets.
- Document routine polling, following a frame to its receivers in Grafana, diagnosing missing frames or delayed reports, rotating credentials, and recovering from backup. [Reception operations](docs/reception.md) · [Transmission and recovery](docs/transmission.md) · [Combined dashboard](docs/combined.md)

**Completion criterion.** The station collects unattended after reboot, the backlog drains after an outage, and the operator can verify restored evidence and identify any interval with incomplete coverage.

### 4. Verify the handbook and publish the native Pi alpha

[Phase 4 implementation plan](engineering/plans/phase-4-native-pi-alpha.md)

- Run the collector and pinned producer verification suites against the release candidates. Verify clean installation and upgrade with the exact WsprryPi and Wsprry Insights versions testers will receive. [Verification instructions](CONTRIBUTING.md#verification)
- Have a tester start at the draft release page and follow the published instructions to install both roles, enroll a Pi, find a completion in Grafana, and diagnose an interrupted collector connection. Correct any step that required verbal help and run the strict handbook build.
- Publish the prerelease with compatible versions, supported platforms, installation instructions, known limits, and an issue-reporting link. Describe the bounded Pico trial and explain how to interpret apparent frequency offsets when numerical advice is withheld.

**First-alpha release criterion.** A tester using the release candidates and handbook alone can answer “Did my Pi complete this transmission, who reported hearing it, and was collection complete?”

## Post-Alpha — Sustained Pico Collection and Qualified Frequency Advice

### 5. Qualify sustained Pico collection

[Phase 5 implementation plan](engineering/plans/phase-5-sustained-pico-collection.md)

- Commission one Pico and trace a known completion through its enrolled Pi’s receipt store, station queue, collector, and timeline. Verify the physical frame identity across replay.
- The Pi shares a 256 MiB rolling History store between native observations and signed receipts. Both lanes target seven trusted days. Use the [producer workload and cutover evidence](https://github.com/WsprryPi/WsprryPi/blob/devel/docs/development/history-observation/validation.md#item-2-candidate-qualification) for sustained admission beyond the 2,048-receipt trial ceiling, early expiry, and missed-publication counts. The commissioned-Pico trial still needs a delivery outage, recovery, replay, and reassignment to another Pi. [Commissioned-Pico qualification plan](engineering/plans/phase-5-sustained-pico-collection.md)
- Extend the operator guide with commissioning, monitoring remaining capacity, recovery, and moving a Pico between Pis.

**Completion criterion.** Collection continues beyond the trial ceiling with durable evidence of delivery or loss, and replay still counts each physical completion once.

### 6. Qualify frequency diagnostics and numerical advice

[Phase 6 implementation plan](engineering/plans/phase-6-frequency-advice.md)

- Publish diagnostics from independently attributable station frames. Verify the decoder’s frequency convention and reporting precision before interpreting apparent offsets.
- For the first selected backend and profile, establish the frozen transmitter setting, execution timing, synthesis uncertainty, two independent receiver references, and a corroborating receiver. Qualify the method on both 20 m and 40 m. [Frequency qualification record](engineering/development/slice-e-frequency.md)
- Verify the sign, units, starting value, and bounds of a suggested change. If the operator applies it through the existing station workflow, evaluate it using a fresh, independent observation window.
- Document the qualified configuration, evidence requirements, reasons for withholding advice, and how to interpret and independently evaluate a manual change. [Frequency guide](docs/frequency.md)

**Completion criterion.** Insights can justify a numerical suggestion for the qualified configuration, explain a withheld suggestion, and evaluate an independently applied change.
