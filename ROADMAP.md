# Wsprry Insights Alpha Release Roadmap

Implementation slices A through E established the collector, station forwarding, frame-to-report matching, dashboards, and frequency analysis using hardware-free fixtures. This roadmap covers the remaining work to put native Pi history in an operator’s hands. Milestones 1–5 lead to the first alpha. Each milestone includes operator documentation and an observable completion criterion. [Implementation records](README.md#development) · [Operator manual](docs/index.md)

Track implementation status in the [short-form TODO list](TODO.md).

## Operator experience

The intended entry point is a station, band, and selected UTC timespan. Keep that selection when moving between reception geography, performance, frequency analysis, and raw frame history. Phase 3B verified the frame-to-report workflow and a paired comparison. The work below describes the remaining operator experience.

### Where was I heard?

The station reception map is the pilot landing page. It shows transmitting and receiving grid centers for a station, band, and UTC range. A receiver marker opens its individual reports, including SNR. Shared locations retain separate callsigns. The paths table preserves distinct transmitter and receiver grids. A single selected path shows a great-circle arc, distance, and initial bearing. Grid centers give approximate endpoints. Missing receiver locators and disputed source revisions remain inspectable and count toward the unmapped total.

Use the same map for a single frame. Selecting a completion filters the map and report list together. Selecting a reporter takes the operator back to the frames it heard. A compatible callsign, band, and cycle makes a report visible even if its offset is large. Show uncertain attribution explicitly. Keep the completed-frame timeline directly accessible as the raw record. The 17:22 UTC pilot frame accounted for 39 distinct source IDs from 39 reporting callsigns, all mapped. The longer pilot selection included 221 captured ordinary reports. [Station map guide](docs/reception.md#station-reception-map)

#### WsprDaemon per-receiver reports

Rob Robinett (AI6VN) approved use of the public `wsprdaemon.spots` table to show individual receivers’ decodes of a station’s transmissions. He asked that the implementation honor three requests:

1. Keep each installation’s queries modest. Query one transmitter callsign with a bounded lookback, allow at least ten minutes between polls, and cache previously fetched data so each poll requests only the missing interval.
2. Send queries to [http://wd10.wsprdaemon.org](http://wd10.wsprdaemon.org). Leave wd1 and wd2 out of the endpoint configuration so the WsprDaemon team can manage load on its volunteer-run servers.
3. Credit “WsprDaemon ([http://wsprdaemon.org](http://wsprdaemon.org))” and the receiving stations when presenting their reports.

The collector and dashboard passed fixture verification and the live AA0NT comparison. The selected frame showed all 43 WD10 receiver decodes, including five at KX4AZ/T. [Acceptance record](engineering/development/wd10-reception.md#live-aa0nt-acceptance)

The [WD10 collector requirements](engineering/plans/wd10-reception.md) cover scheduling, storage, attribution, dashboard counts, and acceptance.

Ask Rob for Nathaniel Frissell’s (W2NAF) research guide, `wsprdaemon_extended_spots_access.md`. HamSCI cites it as `polar-psws/docs/wsprdaemon_extended_spots_access.md`, dated July 28, 2026. It covers access to the extended spot data, worked queries, and data-quality caveats. [HamSCI’s citation to Frissell’s guide](https://github.com/HamSCI/wsprsonde.hamsci.org/blob/9802cb05794b25bd2bf259a7f0265a865e3bf26f/docs/requirements_wsprsonde_management_system.md#L1200) · [Station census background reading](https://github.com/HamSCI/madrigal_harc_2026/blob/1225cb0f6e6121092a515b6e661cc65276d072f6/maps/wspr-station-census/README.md#provenance)

Two public HamSCI references also apply to the implementation:

- The station census documents callsign case, missing coordinates, band codes, and how multiple receivers at a site affect spot counts. [Station census column notes](https://github.com/HamSCI/madrigal_harc_2026/blob/1225cb0f6e6121092a515b6e661cc65276d072f6/maps/wspr-station-census/docs/COLUMNS.md)
- HamSCI uses `wsprdaemon.spots.frequency_mhz` for 0.1 Hz resolution when the receiver supplies that precision. [WsprSonde frequency field notes](https://github.com/HamSCI/wsprsonde.hamsci.org/blob/9802cb05794b25bd2bf259a7f0265a865e3bf26f/README.md#L81)

### What changed over time?

Use one physical transmitter, planned frequency, and selected timespan as the starting point for performance comparisons. Mark observed calibration and configuration boundaries and summarize consistent stretches separately. Compare frames completed, cycles with a report, distinct reporters, reach, and SNR. Show both the overall reception footprint and changes among the same reporters, with sample counts. Receiver turnover can explain an apparent change in reach or signal strength. UTC-hour and band breakdowns remain available for exploration. Ranking or prescribing operating windows is outside the operator goals.

### How is my reported frequency changing, and what should I do?

Give frequency feedback a dedicated dashboard accessible from the station view. Lead with the recommendation for the selected timespan, its signed RF shift in Hz, the number of reporters and cycles behind it, and how it performed on later observations. Show adjustments and their before/after results on the same time axis. Ordinary reports support an empirical adjustment. A qualified backend-specific setting remains a separate level of advice.

Plot signed offset against UTC for each reporter and a summary for returning reporters. Keep isolated points, breaks in coverage, and setting changes visible. Offer short spans for changes over consecutive frames and longer spans for recurring time-of-day behavior. Compare individual receiver paths with peers. For a selected path, station and receiver sunrise/sunset markers can help investigate a recurring shift if the date and locators are known. Treat clock behavior, propagation, and Doppler as possible explanations. Establishing a cause requires independent evidence. Label the between-frame offset trend separately from a decoder's within-frame drift field.

### How complete is this picture?

Put coverage in the same view as the result. Show confirmed completed frames, distinct cycles with a captured report, distinct cycles searched within the stated source scope, and cycles with incomplete or unknown retrieval. Label the last station delivery and last successful reception search separately. Make missing geometry, ambiguous identities, and late or disputed reports inspectable. The longer pilot interval provides an acceptance example: 89 completions and 75 cycles with a captured K9TRV-2 report. The remaining 14 have no observation from that reporter at the lookup cutoff. Receiver availability and decode probability remain unknown.

### How do I return to my station?

Collection services run independently of Grafana or an open browser. Phase 3A verified outage replay, reboot, and isolated restore. A durable portal still needs an agreed always-on host, stable URL, access policy, polling scope, and backup ownership. Decide whether access is LAN-only or authenticated remotely before deployment. Verify that a desktop and a phone can open the same bookmarked station view after a host restart, see the latest delivery and search status, and drill into a report without horizontal scrolling for the essential fields. The Mac loopback viewer and static pilot snapshot are development tools.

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

**Status** ✅ Unattended collection and the on-air operator workflow verified. [Phase 3 implementation plan](engineering/plans/phase-3-unattended-native-pi.md)

#### 3A. Verify unattended collection and recovery — ✅ Complete

During the closed-system pilot, all 14 wspr.live scans completed with zero reports. Separate dashboard fixtures verified how Grafana displays a match, an ambiguous match, a failed retrieval, and a successful search with zero reports. Direct SigMonD collection remains deferred pending access and a dated receiver roster. [Pilot trial record](engineering/development/phase-3-unattended-native-pi.md)

**Completion evidence.** Both hosts resumed service after reboot, all 13 queued deliveries replayed exactly once after the outage, credential rotation succeeded, and two isolated restores from off-host backups reproduced the saved evidence. The operator guides cover polling, tracing a frame in Grafana, identifying coverage gaps, and recovering from backup. [Reception operations](docs/reception.md) · [Transmission and recovery](docs/transmission.md) · [Combined dashboard](docs/combined.md)

#### 3B. Explore station history and compare reception

**Status** ✅ Closed December 1, 2026. The standard dashboards accounted for all 39 reports from the 17:22 UTC frame. Of the 30 receivers that also heard the 18:00 UTC frame, 28 reported it closer to the planned frequency. [Phase 3B acceptance plan](engineering/plans/phase-3b-on-air-receiver-matching.md) · [Field verification](engineering/development/phase-3-unattended-native-pi.md#standard-dashboard-workflow)

**Completion criterion.** An operator can select a completed frame on the standard transmission timeline, inspect individual reports including apparent frequency outliers, see agreement and repeatability, and compare the same reporters before and after a settings change. Retain coverage gaps and unresolved identities. Use the observed frames and reports as denominators. No receiver tolerance publication is required.

### 4. Prepare the Insights Forwarder for independent installation and shared-host operation

#### 4A. Package the Insights Forwarder for independent installation and upgrades through APT

**Status** ▧ Not started. Insights will own the Forwarder’s service lifecycle, configuration, and existing queued observations. Document how to install, verify, and upgrade the Forwarder independently of the WsprryPi installer.

**Completion criterion.** On a disposable fixture, install the Forwarder through APT, verify it, then upgrade it through APT without invoking the WsprryPi installer at any step. Verify that the service honors its saved enablement setting, retains its configuration and credentials, and replays previously queued observations without counting any completion twice.

#### 4B. Run Insights alongside WsprryPi on arm64 Raspberry Pi OS Trixie

**Status** ▧ Not started. [Shared-host implementation plan](engineering/plans/shared-host-trixie.md)

**Completion criterion.** Verify a clean shared-host installation on a disposable fixture using the APT package from 4A. Qualify shared-host operation on wspr5 after separate authorization.

### 5. Verify the handbook and publish the native Pi alpha

[Phase 5 implementation plan](engineering/plans/phase-5-native-pi-alpha.md)

- Run the collector and pinned producer verification suites against the release candidates. Verify clean installation and upgrade with the exact WsprryPi and Wsprry Insights versions testers will receive. [Verification instructions](CONTRIBUTING.md#verification)
- Have a tester start at the draft release page and follow the published instructions to install both roles, enroll a Pi, find a completion in Grafana, and diagnose an interrupted collector connection. Correct any step that required verbal help and run the strict handbook build.
- Publish the prerelease with compatible versions, supported platforms, installation instructions, known limits, and an issue-reporting link. Describe the bounded Pico trial and explain how to interpret apparent frequency offsets when numerical advice is withheld.

**First-alpha release criterion.** A tester using the release candidates and handbook alone can answer “Did my Pi complete this transmission, who reported hearing it, and was collection complete?”

## Post-Alpha — Sustained Pico Collection and Qualified Frequency Advice

### 6. Qualify sustained Pico collection

[Phase 6 implementation plan](engineering/plans/phase-6-sustained-pico-collection.md)

- Commission one Pico and trace a known completion through its enrolled Pi’s receipt store, station queue, collector, and timeline. Verify the physical frame identity across replay.
- The Pi shares a 256 MiB rolling History store between native observations and signed receipts. Both lanes target seven trusted days. Use the [producer workload and cutover evidence](https://github.com/WsprryPi/WsprryPi/blob/devel/docs/development/history-observation/validation.md#item-2-candidate-qualification) for sustained admission beyond the 2,048-receipt trial ceiling, early expiry, and missed-publication counts. The commissioned-Pico trial still needs a delivery outage, recovery, replay, and reassignment to another Pi. [Commissioned-Pico qualification plan](engineering/plans/phase-6-sustained-pico-collection.md)
- Extend the operator guide with commissioning, monitoring remaining capacity, recovery, and moving a Pico between Pis.

**Completion criterion.** Collection continues beyond the trial ceiling with durable evidence of delivery or loss, and replay still counts each physical completion once.

### 7. Qualify frequency diagnostics and numerical advice

[Phase 7 implementation plan](engineering/plans/phase-7-frequency-advice.md)

- Publish diagnostics from independently attributable station frames. Verify the decoder’s frequency convention and reporting precision before interpreting apparent offsets.
- For the first selected backend and profile, establish the frozen transmitter setting, execution timing, synthesis uncertainty, two independent receiver references, and a corroborating receiver. Qualify the method on both 20 m and 40 m. [Frequency qualification record](engineering/development/slice-e-frequency.md)
- Verify the sign, units, starting value, and bounds of a suggested change. If the operator applies it through the existing station workflow, evaluate it using a fresh, independent observation window.
- Document the qualified configuration, evidence requirements, reasons for withholding advice, and how to interpret and independently evaluate a manual change. [Frequency guide](docs/frequency.md)

**Completion criterion.** Insights can justify a numerical suggestion for the qualified configuration, explain a withheld suggestion, and evaluate an independently applied change.
