# Wsprry Insights TODO

[Long-form roadmap](ROADMAP.md) · Implementation status: ▧ not started · ⏳ in progress · ✅ complete

## First alpha — Native Pi history

1. ✅ [Package the collector and station installers](engineering/plans/phase-1-installers.md) and verify upgrades preserve data, credentials, and queued observations. [Prompt](engineering/prompts/phase-1-installers.md)
2. ✅ [Prove one native Pi and one UTC slot](engineering/plans/phase-2-first-station.md). The forwarded frame counted once before import and after each of two identical imports. [Pilot evidence](engineering/development/phase-2-first-station.md) · [Prompt](engineering/prompts/phase-2-first-station.md)
3. ▧ [Run native Pi history unattended](engineering/plans/phase-3-unattended-native-pi.md). Verify reboot, outage recovery, credential rotation, backup restoration, and coverage gaps. [Prompt](engineering/prompts/phase-3-unattended-native-pi.md)
4. ▧ [Verify the handbook and publish the native Pi alpha](engineering/plans/phase-4-native-pi-alpha.md) after an unaided tester can identify a completion, its receivers, and collection coverage. [Prompt](engineering/prompts/phase-4-native-pi-alpha.md)

## Post-alpha

5. ▧ [Qualify sustained Pico collection](engineering/plans/phase-5-sustained-pico-collection.md) beyond 2,048 receipts per Pico, with delivery or loss accounted for across outages, replay, and reassignment. [Prompt](engineering/prompts/phase-5-sustained-pico-collection.md)
6. ▧ [Qualify frequency diagnostics and numerical advice](engineering/plans/phase-6-frequency-advice.md) for one profile on 20 m and 40 m. Explain withheld advice and independently evaluate an operator-applied change. [Prompt](engineering/prompts/phase-6-frequency-advice.md)
