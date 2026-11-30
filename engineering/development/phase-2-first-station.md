# Phase 2 first-station pilot

## November 30, 2026

Phase 2 is in progress. The pilot collector is available. Live Setup enrollment and the first native frame remain open. The [pilot plan](../plans/phase-2-first-station.md) records the selected station and the one-fetch authorization.

### Collector and station preflight

A copy of the Phase 1 Ubuntu 24.04.5 arm64 VM disk was booted against a private copy of the original backing image. Its SHA-256 matched the [Phase 1 record](phase-1-installers.md). Outbound guest traffic was initially isolated. On the copy, the fixture poller and ingest service were disabled. The existing collector runtime was retained. A separate systemd ingestion unit uses a fresh PostgreSQL database, its own admission fence and service credentials, and the production ingestion application. The original guest and its fixture database were preserved.

After schema initialization, the pilot database returned schema version 6, zero enrolled stations, zero delivery rows, and zero timeline rows. After restarting the VM, the pilot service was active, scheduled polling was disabled, and the pilot database still had zero deliveries. The station connected to the published pilot endpoint. The peer certificate fingerprint matched the collector's copy and a separate hostname and chain verification returned code 0. These checks did not consume the wspr.live request.

On the Pi, the running backend and web service reported WsprryPi `0ff0459f`. The provisioned reader reported a ready native snapshot with zero active frames. The installed Setup page loaded and listed the local Pi, but lacked the Insights panel. The Trixie-tested station archive matched its pinned digest after staging. [Station archive and Trixie package verification](station-destination.md#raspberry-pi-os-trixie-station-package-verification)

### WsprryPi integration blocker

The repaired WsprryPi revision `2c9e4a9c` still restricts the producer helper to arm64 Bookworm. On the selected arm64 Trixie station, invoking its Setup enable preflight with `runtime=True, check_only=True` reached `check_producer_support` and returned `ValueError: station candidate requires 64-bit Bookworm`. The ordinary upgrade also checks producer support when an observation drop-in exists on a station without an installed Insights package. The read-only check left the running station unchanged. A producer revision supporting this host through the normal upgrade and Setup paths is required. [WsprryPi platform check](https://github.com/WsprryPi/WsprryPi/blob/2c9e4a9cbd3e28e37d0be73871eecf5e3bc61653/scripts/history_install.py#L142-L148)

### Independent verification

The hardware-free suite passed all 91 tests against disposable PostgreSQL. A separate rehearsal admitted synthetic observations through the collector's batch path, selected one eligible native frame, checked the digest against the captured terminal, and ran the station guide's delivery-to-timeline join. On a mocked complete zero-row retrieval the selected frame reported `no_collected_match`. Two CLI imports of identical fixture bytes each succeeded. The selected frame occurred once in the timeline and once in the offline slot report after forwarding alone and after each import. Its terminal digest and native publication position stayed identical. A subsequent mocked timeout produced `fetch_failed` and retained the preceding successful snapshot timestamp. The strict handbook build passed. [First station walkthrough](../../docs/first-station.md)

### Open acceptance criteria

| Criterion | Station evidence |
| --- | --- |
| Enrollment and first durable delivery | Pending the WsprryPi platform fix. The station package was staged only. No pilot forwarding preference or acknowledgment has been established. |
| Native frame and independent replay | Awaiting the first normal completion after enrollment. Live baseline, first import, and second import counts are unmeasured. |
| Reception | Zero live requests made. The first fetch remains authorized only for the selected frame's band after its slot closes. A retry requires fresh permission. |
| Operator quickstart | Commands and report interpretation rehearsed with fixtures. The live Setup steps and first-frame evidence remain to be checked on the selected Pi. |
