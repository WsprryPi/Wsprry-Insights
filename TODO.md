# Wsprry Insights TODO

[Long-form roadmap](ROADMAP.md) · Implementation status: ▧ not started · ⏳ in progress · ✅ complete

## First alpha — Native Pi history

1. ✅ Package the collector and station installers and verify upgrades preserve data, credentials, and queued observations. [Installer qualification](engineering/development/phase-1-installers.md)
2. ✅ Prove one native Pi and one UTC slot. The forwarded frame counted once before import and after each of two identical imports. [Pilot evidence](engineering/development/phase-2-first-station.md)
3. ✅ [Run native Pi history unattended](engineering/plans/phase-3-unattended-native-pi.md). Unattended recovery and the field dashboard workflow verified.
   - 3A. ✅ [Verify unattended collection and recovery](engineering/development/phase-3-unattended-native-pi.md). Complete.
   - 3B. ✅ [Explore station history and compare reception](engineering/plans/phase-3b-on-air-receiver-matching.md). Closed December 1, 2026. [Dashboard verification](engineering/development/phase-3-unattended-native-pi.md#standard-dashboard-workflow)
4. ▧ Prepare the Insights Forwarder for independent installation and shared-host operation.
   - 4A. ▧ [Package the Insights Forwarder for independent installation and upgrades through APT](ROADMAP.md#4a-package-the-insights-forwarder-for-independent-installation-and-upgrades-through-apt). Assume responsibility for its service lifecycle, configuration, and existing queued observations. Eliminate reliance on the WsprryPi installer for installation, verification, and upgrades.
   - 4B. ▧ [Run Insights alongside WsprryPi on arm64 Raspberry Pi OS Trixie](engineering/plans/shared-host-trixie.md). Verify a clean shared-host installation on a disposable fixture. Qualify shared-host operation on wspr5 after separate authorization. [Prompt](engineering/prompts/shared-host-trixie.md)
5. ▧ [Verify the handbook and publish the native Pi alpha](engineering/plans/phase-5-native-pi-alpha.md) after an unaided tester can identify a completion, its receivers, and collection coverage. [Prompt](engineering/prompts/phase-5-native-pi-alpha.md)

## Post-alpha

6. ▧ [Qualify sustained Pico collection](engineering/plans/phase-6-sustained-pico-collection.md) beyond 2,048 receipts per Pico, with delivery or loss accounted for across outages, replay, and reassignment. [Prompt](engineering/prompts/phase-6-sustained-pico-collection.md)
7. ▧ [Qualify frequency diagnostics and numerical advice](engineering/plans/phase-7-frequency-advice.md) for one profile on 20 m and 40 m. Explain withheld advice and independently evaluate an operator-applied change. [Prompt](engineering/prompts/phase-7-frequency-advice.md)

## Reception sources

- WD10 per-receiver collection and dashboard inspection are implemented and verified with local fixtures. The [live AA0NT comparison](engineering/development/wd10-reception.md#live-aa0nt-acceptance) matched Rob’s counts of 43 receivers overall and five at KX4AZ/T. [Requirements](engineering/plans/wd10-reception.md) · [Fixture verification](engineering/development/wd10-reception.md)
- ▧ When Rob Robinett (AI6VN) sends Nathaniel Frissell’s (W2NAF) `wsprdaemon_extended_spots_access.md`, review its schema notes and data-quality caveats against how Insights interprets the WD10 receiver and frequency fields.
