# Wsprry History implementation plan

## Status and scope

Tracking issue: [WsprryPi #477](https://github.com/WsprryPi/WsprryPi/issues/477).

This file, `docs/development/transmission-history-grafana-plan.md` on `WsprryPi/Wsprry-History` `main`, is the authoritative implementation plan for Wsprry History. WsprryPi TODO links and any copied plans are references to this authority, not independent specifications. The pinned producer contracts remain authoritative for supplied evidence; resolve any conflict explicitly before implementation. Work in the Wsprry History project follows this plan and its acceptance gates. Plan publication authorizes no implementation or deployment.

An on-demand collector candidate targets the two major-1 Pi observation streams, PostgreSQL evidence retention, bounded wspr.live slot/band queries, and matched, ambiguous, and unmatched associations with optional station metadata off. That implementation is separate uncommitted work and is not delivered or qualified by this plan. The [repository README](../../README.md) describes the repository entry point; this plan governs the remaining consumer service, Grafana views, SigMonD receiver evidence, and optional enrichments. No station deployment or RF qualification is implied.

Current producer inspection references: WsprryPi `devel` at `195c138e57d239e1fab612511197f973b94d6be2` and WsprryPico `devel` at `61dad03f53f8e1e07a131aa8c790f3aa8c07efc6`. Item 9 marks the WsprryPi producer complete, including Pico delivery; History consumer work remains separately tracked. Use the pinned [consumer handoff](https://github.com/WsprryPi/WsprryPi/blob/195c138e57d239e1fab612511197f973b94d6be2/docs/development/history-observation/consumer-handoff.md), [major-1 schema](https://github.com/WsprryPi/WsprryPi/blob/195c138e57d239e1fab612511197f973b94d6be2/docs/development/history-observation/contract-1.schema.json), [fixtures](https://github.com/WsprryPi/WsprryPi/blob/195c138e57d239e1fab612511197f973b94d6be2/docs/development/history-observation/fixtures.json), and [validation manifest](https://github.com/WsprryPi/WsprryPi/blob/195c138e57d239e1fab612511197f973b94d6be2/docs/development/history-observation/validation.md) as the source-contract baseline. Inspection refs do not establish deployment or physical qualification of this collector. Historical source citations below explain earlier limitations only and must not override the delivered contract.

## Delivered producer boundary and remaining consumer work

The delivered Pi producer remains `wsprrypi.history-observation` major 1. Do not implement the earlier proposed major-2 remote-record/polling design. Each transmitting Pi exposes its own locally executed frames through `read`; enrolled Pico frames and coverage/disposition records come from the same Pi's durable receipt store through `read_pico`. `describe` and `snapshot` retain their documented roles. Native and Pico evidence are separate streams with different lifetimes and checkpoints, not one interchangeable event sequence.

Pico delivers device-confirmed completions and Gap records to its enrolled Pi over independently authenticated, purpose-bound acknowledged UDP on Station Wi-Fi. Physical USB Management commissions the History assignment; USB diagnostics and current management polling are not the completion path. The trial uses a 128-entry volatile retry ring while AP-only and replays on Station LAN return. ACK retires an exact Pico retry only after the Pi durably commits the evidence/disposition. Reboot can lose unacknowledged volatile entries: persistent boot generation and Gap/coverage semantics do not make the retry ring durable or guarantee reconstruction. See the [delivery and receipt contract](https://github.com/WsprryPi/WsprryPi/blob/195c138e57d239e1fab612511197f973b94d6be2/docs/development/history-observation/pico-udp/enrollment-and-receipt.md) and its [software and bench qualification](https://github.com/WsprryPi/WsprryPi/blob/195c138e57d239e1fab612511197f973b94d6be2/docs/development/history-observation/validation.md); deferred extended bench tests remain separate.

History reads the Pi's supported local API; it neither listens for Pico UDP nor receives the assignment keys, ACKs Pico packets, opens another USB port, or grants itself management authority. Producer data capture is complete for the recorded scope, not a promise of lossless history. New producer fields, retention changes, control interfaces, and supported-host changes require separately authorized coordinated work.

Keep three acknowledgments distinct: Pico-to-Pi durable receipt, History-side durable retention with its source checkpoint, and central ingestion acknowledgment. Reading a page does not cause producer deletion or acknowledge central delivery. The trial has no consume-ACK or read-triggered deletion. Before production rollout, agree retained evidence and any later authorized compaction/loss policy with the producer; History must not read private SQLite or invent an ACK/deletion API.

Pin the producer revisions and validate the exact schema, advertised limits, source bindings, and fixtures before consumer changes. The existing on-demand collector work is not evidence that the planned daemon, HTTPS delivery, dashboards, optional enrichment, or deployment gates are complete. Preserve current collector work without beginning or extending implementation under this plan update.

## Intended outcome

An operator can compare reception across bands, UTC hours, distances, and directions, then inspect confirmed completed transmissions from each physical transmitter and the public reception reports attributable to their individual WSPR frames. Missing observations, incomplete upstream retrieval, and ambiguous station identity remain visible.

The initial charts describe observed reception. They do not establish receiver availability, decode probability, independent RF accuracy, actual radiated power, antenna gain, or propagation failure from missing spots.

### Completed-transmission presentation scope

Grafana transmission records, timeline entries, counts, and transmission drill-downs include only confirmed completed transmissions. Confirmed means supported transmitter-software evidence of successful completion bound unambiguously to a physical executor and execution; it is not independent verification of RF output. Preserve the original source outcome: a presentation state shared by completion and skip is not sufficient. Armed, running, failed, canceled, aborted, skipped, incomplete, and ambiguously bound observations do not appear as transmission rows or contribute to completed counts. A final idle snapshot, elapsed planned duration, or reception spot alone cannot establish completion. Slice A must verify producer coverage against the [Pico WSPR frame requirements](#required-pico-wspr-frame-evidence).

Retain only the supporting observations needed to establish completion, deduplicate it, and preserve available accepted callsign/locator, advertised power, mode, frequency/placement, frame bindings, timing, and provenance. A missing exact start or duration does not invalidate otherwise unambiguous completion; show a completion point or explicitly qualified interval. For historical inputs, preserve missing context and its effect on matching. Every new Pico WSPR completion must satisfy the frame requirements below even when no receiver hears it. Non-completed attempts are not an initial analytical product; any temporary assembly, contradictory outcome, or quarantine evidence stays bounded under an explicit retention/recovery design. Do not export or retain every progress event or unrelated diagnostic merely because it exists.

Collection health is a separate Grafana view/panel for source availability, backlog/freshness, loss, and coverage gaps. Do not turn unavailable slots into unknown transmission rows or interpret a healthy empty completed list as proof that no attempt occurred. Reception charts may still include retrieved spot-only reports without fabricating local completed records. Completed-only counts are not an attempted-transmission or decode-success denominator.

Calibration evidence stays in a separate logical evidence set, with its own eligibility and retention dependencies. Preserve available execution-bound frequency/correction/reference evidence where approved, but do not require a complete calibration chain for ordinary completed-transmission presentation. Missing calibration evidence prevents correction advice, not an otherwise supported completion. Advisory analysis occupies its own view/slice, and the initial completion drill-down does not require calibration detail.

## Feature overview: planned capabilities

The following headlines and descriptions summarize planned end-user capabilities for Wsprry History. They do not describe implemented or released features. Availability requires completed implementation slices, supported observation access, retained evidence, and satisfied acceptance criteria.

- **See where your signal goes.** Explore reception by band, distance, direction, and receiving station.
- **Find your station's best operating windows.** Discover which bands and UTC hours consistently produce reports. These are observed reception patterns, not guarantees or automatic schedule changes.
- **See your completed transmissions together.** Review confirmed completed Pi and Pico transmissions, their individual WSPR frames, and associated reception reports. Collection health is separate; missing completion evidence cannot establish a completed transmission.
- **Connect each transmission to its reception reports.** Select a WSPR frame to inspect who heard it, how far it traveled, and its reported signal strength. Unmatched reports and ambiguous associations remain explicit.
- **Follow your station's performance over time.** Compare reception across days and inspect retained operating periods within the selected retention policy.
- **Understand your frequency drift.** Track apparent frequency offsets across receivers and distinguish stable patterns from changing observations. Receiver and propagation effects remain part of the interpretation.
- **Get correction advice backed by evidence.** Eligible manually calibrated configurations can receive advisory suggestions when verified references and sufficient evidence support them. Changes remain under operator control, and ordinary receiver consensus alone does not qualify a suggestion.
- **Know when the picture is incomplete.** Clearly marked collection gaps, delayed reports, and ambiguous matches help prevent misleading conclusions.
- **Keep collecting when the dashboard is closed.** Background collection retains history independently of the browser, subject to source availability and the configured retention policy.
- **Check your station from a desktop or phone.** Planned Grafana views provide a broad reception overview and focused transmission details, with desktop and mobile review included in implementation acceptance.

Reception charts and the observed transmission timeline come first. Frequency advice is a separate advisory-only slice, initially limited to selected configurations and single-frame WSPR qualification on 20 m with a 40 m cross-check. The approximately 1 Hz target remains provisional, and no accuracy claim or automatic correction is implied. The detailed scope, eligibility rules, unresolved decisions, and acceptance criteria below govern these descriptions.

## Architecture and ownership

### Selected repository and open deployment choice

The selected repository is `WsprryPi/Wsprry-History`, separate from the Pi and Pico application repositories. The design assigns it ownership of the independently testable collector and observation adapters, analytical schemas and migrations, spot matching and advisory analysis, Grafana dashboard definitions, deployment definitions, tests, and its operator documentation. Application-owned producer interfaces remain in their respective repositories. The published planning authority contains this plan and its mockups. The local command-line collector, PostgreSQL schema, and hardware-free verification candidate remain separate uncommitted implementation work. Deployment remains a separate choice.

The deployment choice remains open between a dedicated Linux VM and a spare Raspberry Pi. The exact host, Pi model if applicable, operating-system version, and storage device are not selected. The provisional sizing target is 2 vCPUs for a VM, or comparable available CPU capacity on a Pi, 4 GB RAM, and 100 GB of SSD-backed storage for the colocated collector, PostgreSQL, and Grafana. These are planning resources, not measured requirements or a hardware purchase decision; validate them against actual ingestion, queries, retention, and maintenance headroom. Backup capacity is additional.

The proposed deployment keeps those services on one always-on Linux host, separate from active transmitter execution and browser lifecycle. Service packaging and exact resource limits remain open. A station-side adapter is selected for each enrolled Pi; slice A must qualify the delivered observation API and resolve consumer privilege separation and delivery/checkpoint transactions. Selecting the repository or a host class authorizes no deployment, installation, service changes, or implementation.

### Data flow and authority

```text
Native Pi execution --volatile read--------+
Pico --authenticated UDP/ACK--> enrolled Pi durable read_pico
                                           +--> authorized station reader --> History retained evidence
wspr.live wspr.rx --bounded HTTPS GET-------+                              --> PostgreSQL --> views
Selected SigMonD receivers --bounded WSPRdaemon rx_ext queries--> History evidence
```

The diagram shows source ownership and evidence flow. Automated station forwarding and Grafana are planned service paths; the existing on-demand import path does not establish their deployment.

One collector runs on an explicitly selected always-on Linux host, which may be a Pi or a separate computer. Collection is independent of an open browser. The collector observes, normalizes, retains, and associates data; it has no transmission, scheduling, configuration-write, or recovery authority. Database or collector failures must not delay or alter transmitter execution.

Pico completion evidence is delivered to its enrolled Pi and exposed by `read_pico`. Native Pi completions use `read`. USB logs are optional diagnostics, not completion authority; no direct Pico polling/status adapter is required for the initial History path. Validate supported access against the pinned producer handoff rather than treating internal control sockets or browser routes as collector APIs.

### Product-neutral observations and reuse

The planned observation interface describes station evidence independently of Grafana panels, analytical database tables, or a particular consumer. Keep the bounded, independently versioned observation envelope, source and execution identities, timestamp meanings, provenance, explicit unavailable values, and coverage semantics in the producer contract. Wsprry History owns its analytical projections, spot associations, retention policies, and presentation choices. Consumer-specific chart fields and derived metrics do not belong in the transmitter export merely because a dashboard uses them.

Wsprry History is the sole initial consumer in this plan. Product neutrality supports reuse of the approved evidence without expanding the initial field/event allowlists, adding producer capabilities, or building a general-purpose distribution service. Preserve confirmed-completion evidence and minimal supporting context, separate collection health, and separately approved calibration evidence. These observations support history and analysis; they do not establish a complete live execution monitor, unrestricted log feed, or lossless archive.

Potential uses illustrate reuse opportunities, not approved deliverables:

| Potential consumer | Use of approved observations | Boundary |
| --- | --- | --- |
| Station logbook | Confirmed transmissions and attributable reception reports | Preserve completion and association uncertainty |
| Fleet monitor | Collection availability, backlog, freshness, and coverage gaps | Collection health does not establish live transmitter state |
| Reception explorer | Maps, band comparisons, receiver comparisons, and reception trends | Requires separately retrieved spots and defined analytical semantics |
| Research tools | Authorized data exports for notebooks and propagation studies | Preserve provenance, retention limits, and applicable upstream terms |
| Advisory calibration tool | Apparent frequency analysis and evidence-qualified manual advice | Requires the separate calibration evidence and slice E eligibility gates |
| Notification service | Collection-fault or evidence-supported analytical alerts | Alert delivery and recipients require their own authorization |

Each additional consumer requires separate scope and access authorization, an approved field/origin allowlist, and a defined delivery contract covering authentication, resource limits, replay, acknowledgments, deduplication, retention, and failure handling. Authorization for Wsprry History does not authorize another recipient or transfer its credentials, journal privileges, or calibration-evidence access. Select whether an approved consumer uses a central analytical export or a separately authorized local observation path; this plan does not choose that topology. Any producer-interface expansion remains explicit, separately reviewed work under the applicable Pi/Pico coordination gates. Consumers receive no transmitter-control authority, and their failures must not affect RF execution or existing USB collection.

### Station-side adapter and outbound delivery

The automated reader/forwarder design below remains a consumer service target. It does not imply that the existing on-demand capture/import path already provides daemon lifecycle, central HTTPS delivery, or deployment qualification.

The selected approach uses a small station-side adapter on each enrolled Pi to read permitted local observations and send bounded batches over authenticated outbound HTTPS to the central collector. It runs independently of an open browser. The existing Pi application remains the sole owner of enrolled Pico USB Logging handles, framing, identity checks, maintenance coordination, and collection policy. The history adapter consumes already imported Pico journal records; it does not open Pico Logging, Console, Management, or transmitter-control ports. A central host does not directly read a remote Pi's local journal.

Read-only means no authority to mutate transmitter configuration, schedules, calibration, recovery, service lifecycle, or hardware. The adapter may write its own bounded observation spool and delivery checkpoints. HTTPS batch acknowledgments control history delivery only; they are never device control commands or acknowledgments of transmission success. Central ingestion does not automatically enable logging or enroll new devices. Log collection that is disabled or unsupported produces an explicit unavailable source, not an automatic settings change.

| Source | Planned access | Limit |
| --- | --- | --- |
| Native Pi observations | Existing restricted major-1 `read`, with approved `snapshot` baseline and declared replay window | Volatile replay; producer restart, expiry, or loss requires explicit coverage handling |
| Optional native/imported USB diagnostics | Separately approved, filtered journal reader preserving origin and receipt evidence | Not required for core completion collection; no extra handle, automatic logging, or terminal inference |
| Accepted execution context | Immutable context embedded by the existing producer in terminal/frame records | Missing historical fields remain unavailable; current settings cannot fill them |
| Pico WSPR completion | Read the enrolled Pi’s durable Pico History receipt and its bound frame context through the read-only observation interface | The delivered major-1 producer supplies a typed completed frame, including its payload and nominal RF context. See [required evidence](#required-pico-wspr-frame-evidence). |
| Pico receipt traversal | Existing major-1 `read_pico` using descriptor `pico.origin` and returned `pico.next` | Durable cursor is separate from native replay and journal positions; store incarnation change is a coverage boundary |
| Station-connected Pico | Device-confirmed delivery to the enrolled Pi, independent of USB diagnostic export | History reads the Pi receipt API only; no direct Pico management authentication or polling |

The inspected Pi local event transport admits backend or web-service UIDs, and the web-service identity has broader browser/HTTP capabilities. Do not run the history adapter as either identity or grant it their access as a shortcut. Access to the event socket is not made safe merely by having a client request only reads. If a new observation-only export or role is necessary, identify and review that application change explicitly within the existing coordinated interface gates. Reusing existing observations does not mean that every required access boundary exists.

Separate a minimal local reader/helper from the unprivileged network forwarder. Any journal-read privilege belongs only to the local reader; it has no outbound network role and exposes only fixed, bounded observations. The forwarder accesses only those exported records, its own spool/checkpoints, and scoped ingestion credentials. Neither component receives generic shell execution, sudo commands, service-management authority, GPIO access, Pico control access, or private application database/pairing-key access. A journal unit filter is an output filter, not proof of unit-scoped operating-system read permission; slice A must document any broader journal-read privilege and its containment. The helper-to-forwarder default is the local observation interface below; exact authorization and sandbox policy remain open.

The central collector authenticates each enrolled station and permits ingestion only for that station's explicitly associated Pi/Pico origins. Station authentication does not independently authenticate Pico origin: preserve the Pi-validated purpose-bound receipt/assignment evidence, distinguish that from diagnostic origin claims, and never equate the central station token with the Pico assignment key. Central responses cannot supply shell commands, arbitrary file paths, journal filters, control requests, or remote reconfiguration. This approach includes no inbound station listener or general remote-command channel. The initial authentication default is one opaque ingestion token per station forwarder over verified HTTPS, with administrator-controlled enrollment and overlapping rotation. Certificate trust, credential storage, and provisioning use the selected planning defaults below; the DNS name, renewal tooling, supported OS, recovery procedures, and Pico reassignment remain open. A station credential must not grant direct database administration or Grafana administration.

Proposed delivery requirements:

- Source-read checkpoint advancement requires durable station-spool retention of the corresponding observations. Preserve journal cursors and origin/boot/sequence separately; distinguish filtered sequence gaps from positively observed loss.
- Central acknowledgment requires durable commitment of the batch observations and deduplication/checkpoint state. Retry unacknowledged delivery with bounded backoff and idempotent deduplication; lost responses must not inflate history or counts.
- Release acknowledged spool records according to the agreed delivery contract. A local enqueue or network write is not proof of central retention.
- Collector outages, slow responses, and database backpressure cannot block RF execution or the existing Pi USB collector. The provisional queue and delivery defaults below require validation; their storage format, exact resource enforcement, and failure transactions remain engineering decisions.
- Recover journal entries only while they remain retained. Runtime events are bounded and not a durable archive; boot changes, event-feed resynchronization, journal rotation, spool overflow, and missing sources produce explicit coverage gaps. A fresh snapshot establishes current state, not missed start/completion history.
- Document trust, identity, source completeness, and receipt-time provenance on both sides of the transport. Successful batch delivery cannot conceal source truncation or unavailable replay.

The adapter, its spool, and the central ingestion service belong to the selected Wsprry History repository; application-owned export changes stay in WsprryPi or WsprryPico. This is an architecture decision only. Queue values below are provisional planning defaults; authentication lifecycle defaults still require implementation validation, and the observation-export defaults below still require detailed contract design and validation; remaining engineering choices and implementation/deployment remain unapproved or unresolved as recorded below.

### Observation-export interface defaults

Consume the existing restricted Pi major-1 interface exactly as defined by the pinned [schema and semantic handoff](https://github.com/WsprryPi/WsprryPi/blob/195c138e57d239e1fab612511197f973b94d6be2/docs/development/history-observation/consumer-handoff.md). Producer schemas, field bounds, operations, authorization, and native snapshot/watermark semantics are delivered behavior, not open History design choices. Keep the local API separate from the planned helper-to-forwarder and station HTTPS envelopes; those consumer transports and durable transactions still require their own qualification.

Native `read` carries generation-bound accepted context and terminal evidence. A completed row requires the handoff's eligible context, `outcome=complete`, `reason=confirmed`, `cleanup=confirmed`, and local-owner trust. A snapshot/idle state, ARM, skip, canceled/failed state, log message, or elapsed time alone never establishes completion. Each transmitting Pi is its own executor; a controller's remote Pi presentation cannot stand in for that Pi's native evidence.

Pico `read_pico` carries typed authenticated receipt evidence and coverage/dispositions under its own cursor. Confirm only the delivered source's eligible completions; unknown/incomplete/conflicting evidence contributes health or assembly evidence, not invented identified frames. Keep collecting Pi, physical Pico/boot/occurrence, source sequence, enrollment/assignment, epoch, and boot generation separate. USB origin claims retain their lower trust classification and are not upgraded by ingestion.

No core journal reader is needed to manufacture completion or accepted context. If optional journal evidence is separately enabled, use fixed producing-unit/process and field/event allowlists, preserve opaque cursor and receipt metadata, and document actual OS journal privileges and containment. No caller filters, arbitrary paths, SQL, private settings/key stores, generic command dispatch, or extra Pico ports are permitted. Existing logging policy remains unchanged.

A browser-independent reader uses only the exact producer helper identity and read-only dispatcher. The network forwarder receives approved observations through the planned local handoff and has no producer/control socket, private database, journal, hardware, or Pico access. Checkpoint persistence belongs to History; source reads and Pico ACKs are not History durable commits. Any necessary producer expansion is an explicit scope decision, not an implicit requirement of an adapter.

### Bounded observation-export contract defaults

The table summarizes delivered Pi producer ceilings; the pinned schema, descriptor, and semantic handoff are authoritative, including operation-specific Pico pagination. Validate exact advertised values and refuse an incompatible producer rather than negotiating arbitrary larger limits. Qualify the History client and its separate helper/forwarder envelope within explicit bounds; this table does not authorize producer changes.

| Contract property | Producer ceiling / consumer requirement |
| --- | --- |
| Local framing | Four-byte big-endian length plus one UTF-8 JSON document; request write-half-close and exactly one response plus EOF |
| Request ceiling | 8 KiB |
| Individual observation ceiling | 16 KiB, including approved source evidence and its observation envelope |
| Complete read-response ceiling | 128 KiB, including response envelope, continuation, status, and rejection items |
| Page count | At most 32 observation/rejection items, also bounded by the byte ceiling |
| Snapshot ceiling | Same 128 KiB complete-response ceiling, with bounded fields and collection sizes |
| Continuation ceiling | 4 KiB |
| JSON nesting ceiling | 16 levels |
| Read concurrency | One outstanding read per source per forwarder |
| Request deadline | Five seconds; return promptly with available data |

Use binary KiB units. Measure serialized UTF-8 bytes, including JSON escaping and envelopes; include the fixed framing header in request/response wire ceilings. No compression, arbitrary blobs, or record fragmentation initially. These limits are independent of existing Pi/Pico protocol limits and the separate station-to-central HTTPS batch limits. An oversized eligible observation becomes explicit bounded rejection/loss evidence, never a truncated apparently valid record. Producer per-field bounds and snapshot limits are fixed by the current schema. Consumer decode/scan-work and optional journal budgets must be bounded and tested separately.

Use the delivered `wsprrypi.history-observation` major 1 independently of shared control protocols, HTTPS authentication, and analytical storage. Consume its closed requests/responses and each observation type; define separate closed consumer transport envelopes without redefining the producer. Field access requires a valid document shape; reject duplicate keys, missing/extra fields, wrong types, unsupported versions, and unknown operations. Enforce field-specific lengths, ranges, units, collection bounds, and cross-field consistency among source kind, origin, boot, event, execution binding, and provenance. Represent unavailable values explicitly rather than substituting zero. Use canonical decimal strings for nanosecond timestamps and potentially large counters to preserve exact integer precision. Approved original evidence counts toward the observation ceiling and is allowlisted content, not unrestricted message text.

Capability discovery reports the supported observation schema and limits. An incompatible peer exposes an unavailable-source fault rather than relaxing validation or silently selecting an older contract. The producer contract identifier, major, layouts, and capability checks are fixed by the delivered schema/handoff. Consumer mapping and transport design remain engineering work; no new observation or shared control major is proposed here.

Validate the exact operation-specific response: native `read` uses native window/sequence/coverage fields, while `read_pico` uses its durable receipt cursor and disposition fields. The planned helper/forwarder envelope can normalize traversal status without renaming or reinterpreting producer fields. Complete traversal describes only the selected source/window, not proof of every physical transmission. Advance continuation only through source entries actually examined. Every eligible entry passed must be represented by its observation or explicit rejection/loss item in the response. A page containing only intentionally excluded entries may advance traversal under the recorded allowlist policy; an empty page is not evidence that no transmissions occurred. Exact scan-work and filtered-only-page progress bounds remain open.

Continuations are opaque to the forwarder and bound to source identity, applicable source epoch/boot, and policy revision. Validate them against current authorization; they cannot grant broader reads or become caller-selected journal queries. Persist a continuation only atomically with its observations and rejection/loss decisions. It should survive helper restart where the underlying source and policy remain valid. Runtime producer restart invalidates that runtime position without automatically invalidating a retained journal cursor. Missing journal positions use the recovery procedure below, including exact cursor verification. Producer positions use their delivered validation and recovery rules. Optional journal and helper/forwarder continuations still need their own bounded encoding, validation, and recovery design.

| Rejection condition | Planning default |
| --- | --- |
| Unauthorized peer or operation | Refuse without reading; no continuation advancement |
| Malformed request, unsupported schema, or invalid position | Bounded error; no silent reset or advancement |
| Temporarily unavailable source | Retryable source status; preserve its checkpoint |
| Missing cursor or runtime overrun | Explicit resynchronization/coverage response |
| Eligible source observation malformed or oversized | Bounded rejection item with source position, reason, and safe provenance |
| Forwarder cannot validate the response | Reject the page and preserve the previous durable checkpoint |

A source rejection permits progress only with a durably retained local rejection/loss decision. It is neither a retained completed transmission nor a central-delivery acknowledgment. Return fixed reason codes and safe identifiers; do not echo arbitrary rejected payloads, credentials, or unbounded parser messages. Sanitize and bound optional payload quarantine within the existing reserved queue budget; retain loss metadata when payload retention is inappropriate. If rejection bookkeeping cannot be persisted, stop the affected source checkpoint while other sources may continue. Exact retryable/permanent codes, quarantine allocation, sanitization, and recovery responses remain open.

### Delivered replay domains and physical identity

Maintain independent durable History checkpoints for native Pi replay, Pico receipt traversal, optional journals, upstream spot retrieval, and central delivery. Native replay binds to executor, producer boot, stream epoch, and policy; use `oldest_start` or explicitly record a decision to skip retained evidence at `head`. Native restart or replay expiry can lose uncollected evidence. A snapshot is a current baseline, never proof of missed completions.

Key the Pico checkpoint by collecting Pi and receipt-store incarnation. Start from descriptor `pico.origin`, validate every `read_pico` page, and advance to `pico.next` only atomically with durable retention of all accepted rows, incomplete dispositions, conflicts, and loss decisions. Store reset/incarnation mismatch or invalid cursor preserves the previous checkpoint as a coverage boundary; obtain a fresh descriptor, deliberately replay retained records, and deduplicate. Normal native producer restart does not by itself reset an intact durable Pico store.

Deduplicate Pico physical completions by `(pico, boot, occurrence)`, independently of collecting Pi, assignment, ingestion batch, or delivery cursor. Preserve all receipt/authority provenance. In the exact assignment/epoch/boot-generation scope, Gap `missing_at_receipt` subtracts already committed completions: an empty range is resolved, null means unknown, and a later exact Completion may reconcile a reported missing source sequence. Gap, conflict, and `incomplete_frame` dispositions advance traversal only through durable retention; none adds another completion count. A later attributable conflict invalidates the earlier projection and derived match/advice. Do not deduplicate by USB log sequence or nearby UTC.

Native physical projection remains executor/producer-boot/run/frame, with transport deduplication by stream tuple/record sequence. Keep accepted context with its terminal; a later bound native conflict invalidates the prior completion. Producer replay, source identity, and History delivery acknowledgment are separate keys and state machines.

### Observation replay and recovery defaults

The following are History-side recovery defaults. Apply time lookback and missing-journal-cursor overlap only to separately enabled journal/history imports; they do not replace native producer positions or durable Pico cursors described above. They preserve separate collection health and calibration eligibility and authorize no producer retention, logging policy, service, or device changes.

| Startup or recovery situation | Planning default |
| --- | --- |
| First enrollment without a checkpoint | Replay the last **24 hours as a trial initial lookback**, limited to permitted retained journal observations, assignment authorization, and queue capacity |
| Normal restart with a valid checkpoint | Resume at the successor of the last durably spooled source position; do not replace an exact checkpoint with a fresh time lookback |
| Runtime producer restart, overrun, or unavailable events | Record a coverage gap, establish a new snapshot/event baseline, and reconcile available journal evidence |
| History outside automatic bounds | Require an explicit bounded historical import; do not silently expand replay |

History outside the initial collection window carries no claim about transmission activity. Start live observation promptly while historical replay proceeds, with separate positions until reconciliation completes and deduplication of overlap. Historical replay must not consume all capacity and cause avoidable live-event loss; exact scheduling and resource allocation remain open. Drain retained `read_pico` receipts promptly under fair resource limits, independently of optional journal backfill; do not add direct Pico terminal polling. Retention limits and unavailable source evidence remain explicit.

Use the delivered native `snapshot` readiness/coverage state and associated watermark scoped to the producer boot/session. Consumption of events beyond the watermark requires durable retention of its approved snapshot context. Advance only through events actually returned and durably spooled, never directly to the advertised stream head. Snapshot state must match its watermark; separate snapshot and head reads do not provide this guarantee. Pending/uncertain snapshots retain their documented uncertainty; never replace the delivered contract with a falsely consistent bracket. Consumer ordering and checkpoint transactions still need qualification against the producer fixtures.

Only explicit, unambiguously execution-bound completion evidence creates a completed record. Idle state, ARM acceptance, a planned end time, or a reception report cannot establish completion. A confirmed completion without a known start remains a completion point without invented duration. Current snapshots cannot provide settings for a different historical execution. Snapshot recovery and journal reconciliation do not close coverage gaps without supporting evidence.

The forwarder's durable spool store is the sole owner of persistent source checkpoints. The helper owns journal handles and transient read positions and returns observations with bounded continuation positions. A next-page request requires an atomic local commit of the approved observations and corresponding source checkpoint. Central acknowledgment independently requires committed observations and delivery deduplication; helper reads, local retention, and central delivery are distinct. The helper needs no archive; the producer-owned durable Pico receipts remain separate from bounded native replay.

Maintain separate checkpoints for journal traversal and each runtime producer boot/session. Keep source positions separate from Pico event identities, assignment identities, and HTTPS delivery IDs. Persist the allowlist/parser policy revision with checkpoints; traversing an excluded record under one policy does not establish that an expanded policy has collected its evidence. Reprocessing under a changed policy requires an explicit bounded decision. Exact continuation representation, checkpoint transaction implementation, and filtered-record progress semantics remain open.

Treat journal cursors as opaque and verify the exact entry at the seek result; a nearest available entry is not successful exact replay. Preserve a missing checkpoint and durably record a recovery/coverage incident. Attempt bounded replay from **the last durably recorded journal receipt time minus 10 minutes as a trial overlap**, limited to observations within the existing seven-day queue-age policy and available authorized retention. Deduplicate replay, and establish a new checkpoint only through durable ingestion or an explicitly recorded loss decision. Keep unrecoverable intervals visible in collection health. The ten-minute margin does not guarantee recovery across clock changes; when receipt-time ordering is unreliable, use available boot/monotonic evidence or a conservative bounded scan and retain uncertainty. Exact scan strategy and bounds remain open.

Missing cursors must not block unrelated live sources indefinitely or silently jump the affected source to now with a claim of completeness. Malformed or permanently rejected observations require bounded quarantine or a durable discard/loss decision as a prerequisite for checkpoint advancement beyond them. If durable bookkeeping fails, stop advancing the affected source checkpoint while other sources may continue. Keep detailed quarantine limits, recovery responses, replay resource allocation, and snapshot/read cadences open; the existing five-minute retained unchanged-state checkpoint default is not a safe live-event polling interval by itself.

### Local observation authorization defaults

Producer endpoint and helper identity requirements below are delivered API prerequisites; provisioning and the future helper-to-forwarder service/hardening remain deployment work. Use two separate fixed, non-login service identities: one for the minimal local reader/helper and one for the network forwarder. Resolve the configured accounts to numeric UIDs and fail closed if they are absent or conflict. Do not reuse root, backend, web-service, or interactive operator identity, and do not grant sudo, application administration, hardware groups, pairing keys, or transmitter service-management authority. The producer requires `wsprry-history-reader`, separate `wsprry-history-forwarder`, and group `wsprry-history-observe` with the exact membership/UID checks in its engineering guide. They are not illustrative aliases. Local root remains trusted; this boundary does not protect against a compromised administrator.

Only the helper receives the journal-read privileges required by the selected journal arrangement. The forwarder receives no journal membership or journal-file access, and the helper receives no station HTTPS token or outbound network role. A unit/field filter constrains exported output but does not narrow underlying OS journal permissions. Select and document actual journal privileges and containment explicitly; do not assume unit-scoped read access exists or run the helper as root as a shortcut. The forwarder's own spool/checkpoints and systemd-delivered HTTPS credential remain separate from helper access.

Use two distinct filesystem Unix-domain endpoints in protected runtime directories, separate from the existing control/browser socket directory:

| Endpoint | Planning default |
| --- | --- |
| Pi producer to helper | `/run/wsprrypi-observation/producer.sock`, root:`wsprry-history-observe`, directory `0750`, socket `0660`; helper verifies protected ancestry and backend peer UID 0; producer verifies exact helper UID |
| Helper to forwarder | Helper-service-owned observation listener, directory mode `0750` and socket mode `0660`, with a separate dedicated client group permitting forwarder access only |

The directory owner is the trusted listener service or service manager according to the selected lifecycle design; client identities have no directory write permission and cannot replace listener paths. The producer path, identities, ownership, safe stale-socket handling, and lifecycle are fixed by its guide; its opt-in process argument is `--history-observation`. Only the additional helper-to-forwarder path and service lifecycle remain design choices. Do not reimplement producer cleanup or choose socket activation for it. Provision memberships narrowly and validate actual access, including incidental groups; do not grant the forwarder access to the producer endpoint or either client access to other application sockets. Protect parent directories, reject unexpected ownership/type or symlink substitution, and do not repair suspicious paths by unlinking them without validation.

Use filesystem permissions plus kernel peer-credential checks on each accepted connection. The producer authorizes only the selected helper UID; the helper authorizes only the selected forwarder UID. Clients verify the expected server peer identity and protected endpoint path. Do not authorize by hostname, PID alone, group membership alone, or JSON-supplied identity. Credential or permission mismatches cause refusal and a collection-health fault, not an insecure fallback. If the future helper-to-forwarder listener uses socket activation, qualify its peer identities explicitly; do not alter the delivered producer listener or weaken exact UID checks.

The producer observation endpoint uses its own closed dispatcher permitting only capability/schema discovery, bounded observation reads, and approved current-state snapshots needed for collection recovery. It has no generic control-operation passthrough, caller-selected filters, arbitrary paths, diagnostic/settings dump, or mutation route. Preserve completed-transmission-only presentation, minimal supporting context, separate collection health, and separately identified calibration evidence. A disconnected, overrun, or slow reader must not block transmitter execution or existing USB collection. This endpoint does not grant new access to a network-only Pico or an additional USB handle.

For the helper, the hardening defaults are no outbound networking, only `AF_UNIX` socket creation, no privilege escalation, an empty capability set, private device access, and filesystem exposure limited to required observation sources and runtime paths. For the forwarder, permit required HTTPS/DNS connectivity and its spool/credential while excluding journal, producer/control socket, private database, and hardware access. Exact systemd directives, namespace visibility, inherited descriptors, writable state paths, and supported OS controls remain open and require qualification. A read-only mount does not prevent connecting to a Unix-domain socket; use permissions, endpoint authorization, and explicit path isolation together. Do not weaken the existing transmitter service sandbox to accommodate the observer.

### Station authentication, enrollment, rotation, and revocation defaults

These are selected initial design defaults for a small station fleet, not implemented credentials or qualified lifecycle behavior. They authorize no credential issuance, enrollment, repository creation, or deployment. Keep station-to-collector ingestion separate from Pi/Pico control authentication, observation-export authorization, database administration, and Grafana login.

| Authentication property | Initial default |
| --- | --- |
| Credential | One cryptographically random 256-bit opaque ingestion token per station forwarder, with a non-secret key ID; overlapping rotation permits a temporary replacement token |
| Scope | Ingestion only for the enrolled station and its explicitly approved Pi/Pico origin list |
| Transport | Authorization: Bearer header over HTTPS; no token in URLs, request bodies, diagnostic logs, command-line arguments, source control, or mockups |
| Station protection | Root-owned `0700` directory and `0600` token source file, delivered to the unprivileged forwarder through systemd `LoadCredential=`; no token access for the journal reader/helper |
| Central protection | Store SHA-256 token digests and lifecycle metadata, indexed by non-secret key ID, with constant-time digest comparison; no recoverable plaintext tokens |
| Administration | Separate administrator authority; station tokens cannot issue/rotate credentials, enroll origins, change policy, query history, or administer Grafana/database state |
| Server identity | Validate certificate chain, hostname, and validity; never bypass validation or fall back to plaintext HTTP |
| Redirects | Do not automatically follow ingestion redirects or forward credentials to another host |

Enrollment is explicit and administrator-controlled. Create a station record with stable identity and display name, approve native Pi and individual Pico origins, generate a scoped token, and provision it through a trusted administrative channel. Confirm the first authenticated durable upload against the expected station and permitted origins. Record the enrolling administrator, enrollment time, key ID, and origin authorization. Token possession authenticates the forwarder; supplied station identity is not independent proof that it owns a physical Pi/Pico. Enrollment implementation requires defined identity-verification evidence.

Discovery never expands an origin allowlist automatically. Hostname changes do not change stable identity or require re-enrollment by themselves. Changed machine identity and cloned/conflicting identities require administrator review. A moved Pico requires explicit administrator reassignment under the planning defaults below. Preserve historical authorization periods and origin ownership; discovery cannot authorize a move. Assignment-boundary representation, backlog evidence, and deduplication engineering remain open.

| Lifecycle policy | Initial default |
| --- | --- |
| Token lifetime | 90 days from issuance, enforced centrally |
| Routine rotation | Begin around day 60 through separate administrator authority |
| Expiry warning | When remaining credential lifetime reaches 14 days |
| Old/new overlap | At most seven days, bounded by each token's own expiry; beginning rotation does not extend the old token |
| Old-token retirement | Revoke when either a durable batch is confirmed under the replacement token or the overlap expires, whichever condition occurs first |

These intervals are operational defaults requiring acceptance validation, not externally mandated standards. Provision a replacement atomically and reload it without restarting the transmitter. Retain the previous station-side credential only for the explicitly defined overlap/recovery procedure, then remove it. The station forwarder receives no credential-issuance privilege. An offline station that misses expiry does not receive automatic grace; it queues within the existing capacity/age policy and requires authorized credential recovery. The provisioning and credential-loading defaults below select manual SSH enrollment and a history-forwarder-only restart; exact tooling, rollback within the overlap window, and secret-removal procedures remain open.

Rotation changes the delivery credential, not the identity or timestamps of queued observations. Preserve original station/Pico origins, boot/sequence, and stable delivery identities when retrying under a replacement token. Record the authenticating key ID separately from origin identity. A replay using a replacement credential must not duplicate history or make an old observation appear freshly generated. Administrator changes to origin authorization remain distinct from routine token rotation.

Provide separate revocation operations: revoke an individual key, or disable a station and reject all of its keys. Recheck authentication, expiry, station enablement, and origin authorization on every batch; initially avoid long-lived authorization caches. Define atomic ordering between revocation and an in-flight durable commit, including what a lost acknowledgment means. A committed batch remains historical; a request subject to effective revocation cannot gain ingestion authority from a connection-level check. The revocation/commit transaction order determines which rule applies.

Authentication rejection or certificate-validation failure suspends delivery, exposes an actionable fault, and retains queued observations subject to queue bounds. No bypass, automatic new enrollment, transmitter/configuration change, or continual rapid retry is permitted. Recovery requires the selected trusted credential or certificate procedure. Invalid credentials and operational faults must be observable without revealing secrets; log key IDs and reasons, not token contents or authorization headers.

Revocation stops subsequent authorized ingestion; it does not prove that accepted observations are genuine. Retain station/key provenance so suspected-compromise intervals can be flagged and excluded from calibration advice without silently deleting history. The incident-marking and review policy remains to be specified. Historical data and retained deduplication bindings must not be reassigned to a replacement credential or station to bypass a refusal.

Certificate trust, credential storage, and provisioning use the selected planning defaults below; they are not implemented or qualified behavior. The DNS name, renewal tooling, supported OS/systemd baseline, and detailed recovery procedures remain open. Pico reassignment remains a separate authorization decision. Mutual TLS remains optional, separately scoped work. This plan stores no actual tokens, CA keys, or provisioning secrets.

### Certificate trust, credential storage, and provisioning defaults

Use a stable collector DNS name under an administrator-controlled domain, independent of whether the collector runs on a VM or spare Pi. The default is an automatically renewed public CA certificate with DNS-01 validation, permitting a LAN/VPN-only collector without public ingress for certificate validation. Keep narrowly scoped DNS automation credentials centrally, never on station adapters. The exact DNS name, reachability arrangement, DNS provider, ACME client, and renewal tooling remain open. If domain ownership or automated DNS validation is impractical, select a deliberately provisioned private CA instead; distribute its public trust anchor through the trusted administrative channel and scope it to the adapter where supported. This is an explicit deployment choice, not an automatic fallback.

Stations use the maintained operating-system CA store for public CA trust and verify the server certificate chain, hostname, and validity dates. Prefer TLS 1.3, with TLS 1.2 as the minimum; do not pin individual server certificates. Monitor certificate renewal and expiry. Certificate-validation or clock-validity failures pause delivery, expose an actionable fault, and retain observations within the existing queue limits; never disable verification or fetch a private trust anchor from an unverified collector to recover. Trust-anchor rollover, clock recovery, and renewal-failure procedures remain open.

The station default is a root-owned credential directory with mode `0700` and a token source file with mode `0600`, delivered to the unprivileged history forwarder through systemd `LoadCredential=`. Only the administrator and forwarder receive the secret; the local reader and Pico devices do not. Keep token values out of environment variables, command arguments, ordinary configuration, logs, and Git. The initial baseline uses a protected-file source without requiring TPM-bound encryption; encrypted systemd credentials require selected supported OS/systemd versions and recovery procedures. A different credential mechanism requires an explicit design decision rather than an automatic fallback.

The collector stores a SHA-256 digest of each cryptographically random 256-bit token, indexed by its non-secret key ID, alongside station/origin scope, expiry, and revocation metadata. Compare digests in constant time. Provision a newly generated token once; the stored digest cannot recover its plaintext, and loss requires replacement. Keep station ingestion tokens out of routine backups by default, back up non-secret station identity/configuration separately, and issue a fresh token as part of restoration or station replacement. Exact backup handling, secret removal, and recovery procedures remain open.

Use manual administrator-controlled enrollment initially, supported by a repeatable administrative tool whose commands and implementation remain open:

1. Create the stable station record and explicitly approve its Pi/Pico origins using separate administrator authority.
2. Generate the station-scoped token and verify the destination station's SSH host identity through a trusted process.
3. Transfer the secret through protected input over SSH and install it in the protected credential file, without putting its value in command arguments, terminal output, shell history, or logs. Provision any required private CA trust anchor through this trusted channel.
4. Token transmission requires verified collector HTTPS identity. Start only the history forwarder, and confirm a durable upload under the expected station and key ID.
5. Remove temporary secret material and retain non-secret enrollment/audit metadata. Unattended self-enrollment is outside the initial slice.

For rotation, atomically replace the credential source and restart only the history forwarder to load the new systemd credential; source-file replacement alone does not refresh a running service's credential. Preserve the durable queue, checkpoints, observation origins, and delivery IDs. Confirm durable delivery under the replacement key, then retire the old key under the selected overlap policy. This administrator provisioning procedure does not grant the adapter service-management authority and must not restart the transmitter or existing USB collector. Exact restart-failure, rollback, lost-token, station-replacement, and trust-recovery procedures remain open.

These choices follow [Let's Encrypt DNS-01 guidance](https://letsencrypt.org/docs/challenge-types/), [OWASP TLS guidance](https://cheatsheetseries.owasp.org/cheatsheets/Transport_Layer_Security_Cheat_Sheet.html), and [systemd credential documentation](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec). Qualification must use the selected deployment OS and tooling, rather than assuming current upstream documentation proves support on every station.

### Pico reassignment, backlog-drain, and deduplication defaults

These are selected planning defaults, not implemented reassignment or qualified identity guarantees. Keep the physical Pico origin, the collecting Pi station, and their administrator-approved assignment as separate identities. Preserve the Pico origin across moves; give each assignment its own ID and recorded boundaries. A USB identity remains an observed identity, not cryptographic device authentication. Collection assignment is separate from callsign, location, and calibration context; a move does not automatically establish those settings.

Use non-overlapping ongoing collection authority. For a normal move, an administrator confirms the Pico identity and destination Pi, allows the former station to finish uploading where practical, and records its last observed Pico boot/sequence boundary. Atomically close the old assignment and activate the new one centrally, then confirm an accepted destination-station observation. A return move creates a new assignment rather than reopening an old one. Do not transfer tokens or require token rotation solely because of reassignment. Check token validity, station enablement, and the applicable ongoing-collection or historical-drain authorization on every batch. No reassignment operation authorizes Pico configuration changes, transmitter/service actions, or automatic discovery enrollment.

The former station may drain eligible queued observations for a **trial seven-day window measured from reassignment**, subject to the existing queue age and capacity limits. The drain deadline does not extend queue retention or refresh observation age. This window is independent of credential-rotation overlap, even though both initially use seven days. Closing ongoing collection authority preserves only the explicitly bounded historical-drain permission; revoked/expired credentials or a disabled station remain blocked.

| Former-station submission | Planning default |
| --- | --- |
| Clearly within its closed assignment | Accept within its drain window, subject to valid credentials and applicable origin authorization |
| Collection position exceeds the closed-assignment boundary | Reject; the drain permission does not allow continued collection |
| Assignment boundary cannot be established | Hold for explicit administrator review within bounded quarantine/recovery rules |
| Drain window expired | Require a specifically authorized bounded import; do not reopen ongoing collection authority |

Preserve original collecting station, assignment, source timestamps, receipt provenance, and stable delivery IDs. Prefer a source boot/sequence boundary and, where practical, a centrally registered manifest of pending observation identities as a transfer prerequisite. These bound a claim but do not prove authenticity; claimed UTC alone is insufficient when clocks or station trust are uncertain. If the former station is offline, permit the new assignment to proceed and leave ambiguous old backlog unresolved. An import exception must identify specific bounded records and cannot bypass credential revocation or station disablement. An unresolved record must not silently disappear or block unrelated accepted history; exact per-record responses and recovery semantics remain open.

Deduplicate delivery retries, Pico source events, and derived transmissions separately:

- Delivery retries use a persistent adapter identity plus stable record ID, preserved across restart, rebatching, and credential rotation.
- Pico physical completion uses the delivered `(pico, boot, occurrence)` key; receipt scope additionally preserves assignment, epoch, boot generation, and source sequence. USB diagnostic events use their separate origin/boot/namespace/sequence identity. Neither the diagnostic key nor History delivery identity replaces the physical completion key. Verify mappings against canonical fixtures and preserve multiple authorized receipts without extra completed counts.
- Reconcile distinct observations into a derived transmission only through explicit execution/job bindings. Missing bindings remain unresolved rather than being merged by similar text or nearby timestamps.

For an identical source-event identity and identical original source content, retain one source event with multiple authorized delivery receipts. Different original source content under that identity is a visible conflict, never a silent overwrite; observer-added metadata is compared separately. Where source identity is insufficient, retain unresolved observations instead of claiming deduplication. Authorization precedes duplicate acknowledgment: knowing an existing event ID does not authorize submission or probing. Database uniqueness enforcement must handle concurrent ingestion without replacing authorization checks.

Retain compact deduplication records through every permitted replay window, including when raw payloads expire. Expired drain authority prevents reintroduction with expired deduplication records; a bounded-import exception must explicitly account for expired deduplication evidence. Design retention, identity/content comparison, and exception handling together; do not assume indefinite safe deduplication of imported records.

Treat a move as a new calibration-context epoch and invalidate current correction advice. Preserve historical results, but require fresh eligible evidence for advice in the new context. Ambiguous or conflicting assignment evidence blocks affected calibration advice; a recent backlog upload cannot make old evidence fresh.

Remaining consumer engineering choices include journal-event mapping, assignment-boundary representation across boots or uncertain clocks, backlog-manifest format and registration, bounded-import approval and quarantine procedures, identity/content comparison, deduplication-record retention, and atomic ordering of reassignment, authorization, and concurrent ingestion. These choices require slice A design and slice C acceptance as deployment prerequisites.

### Provisional station queue, batching, and outage defaults

These queue limits govern History-owned spool copies only. They authorize no deletion/compaction of the producer-owned Pico receipt store. The Pico-to-Pi ACK precedes downstream delivery, so receipt reclamation requires a separately agreed producer/consumer retention or explicit loss-disposition policy; successful reads and central ACKs do not create an undeclared consume-ACK.

These are provisional defaults subject to design validation and slice C acceptance, not measured capacity guarantees or authorization to change a station. The station queue holds permitted Pi observations, Pico completion evidence with its frame context, and approved imported Pico logs. Public WSPR spots are fetched centrally and do not consume this station-side queue. A queue budget applies per station Pi across all its enrolled origins, not separately to each attached Pico.

| Queue policy | Provisional default |
| --- | --- |
| Total persistent queue budget | 512 MiB per station Pi, including storage-engine and bookkeeping overhead |
| Ordinary queued observations | Up to 448 MiB within the total budget |
| Reserved budget | 64 MiB within the total budget for bookkeeping, loss records, bounded quarantine, and storage-engine overhead; exact subdivisions remain open |
| Unacknowledged age limit | Seven days, also subject to byte-limit or low-disk handling; this is delivery retention, not central archival retention |
| Usage indicators | Warning at 75% and critical at 90% of the total budget; also report ordinary-observation budget pressure separately |
| Filesystem protection | Suspend ordinary queue growth below 1 GiB available on the queue filesystem; reserve/recovery enforcement remains to be designed |
| Outage qualification target | 72 hours of central unavailability at the measured enrolled-station workload, including agreed headroom |
| Unchanged-state checkpoint | Every five minutes, plus relevant state-change observations; preserve execution/correction context required by retained frames |

Use MiB/GiB as binary units for queue limits: 1 MiB = 1,048,576 bytes and 1 GiB = 1,073,741,824 bytes. The existing central-history estimate of 5–15 KB per frame is only a rough planning proxy for queue demand, not a measured spool record size. At 720 frames/day and the 15 KB assumption, three executors produce approximately 32.4 MB/day of frame history and eight produce 86.4 MB/day, excluding extra idle/status/debug traffic or different queue overhead. These examples support evaluating a 512 MiB starting budget but do not prove 72-hour outage coverage. Allocation acceptance requires measured native and imported-Pico volume, including debug/GPS policy where enabled. Per-origin fairness and noisy-source limits remain open.

Prioritize completion evidence and the minimal accepted context needed to assemble completed records, identity changes, and coverage gaps. Preserve available calibration context separately under its evidence policy; forwarding every lifecycle/progress observation or retaining failed attempts is not required. Coalesce redundant unchanged polls instead of retaining every poll indefinitely. A five-minute checkpoint is a current-state observation, not evidence of unobserved transitions. Required context must survive any coalescing decision. Reclaim acknowledged records; the local queue is not an additional long-term archive or a promise to retain every raw poll for the central 7–30-day policy.

| Delivery policy | Provisional default |
| --- | --- |
| Normal send trigger | Oldest ready unsent record reaches two seconds, or a batch limit is reached |
| Batch bound | 256 records or 256 KiB of uncompressed serialized request body, whichever comes first, including envelope overhead |
| Concurrent uploads | One per station adapter |
| Connection timeout | Five seconds, bounded by the whole-request deadline |
| Whole-request deadline | 15 seconds |
| Catch-up rate | At most 1 MiB/second of uncompressed request-body data per station, additionally bounded by central admission |
| Delivery order | Oldest first with fairness across origins and preserved per-source ordering; exact catch-up/health scheduling remains open |
| Transient retry | Randomized exponential backoff beginning around one second and growing to a 60-second maximum local backoff; honor valid longer server `Retry-After` instructions |

The send trigger is a scheduling target while connected and admitted, not a two-second end-to-end latency guarantee. Persist stable delivery identities and keep unacknowledged observations across process restart. A central acknowledgment must bind the accepted batch/records and mean durable central storage, not merely HTTP receipt. Lost acknowledgments trigger replay and deduplication, never inflated history or premature queue deletion. Per-record limits, compression policy, acknowledgment shape, oversize-record treatment, and storage/checkpoint formats remain open. Do not truncate observations silently to meet a batch limit.

Provisional outage and failure behavior:

- Network/central failures leave collection running locally while capacity permits, with bounded retry and no transmitter or USB-collector backpressure.
- Central overload honors valid `Retry-After` instructions and reports the delayed state. Define malformed/excessive-header handling without creating a tight retry loop or bypassing admission.
- Authentication rejection or certificate-validation failure suspends delivery and surfaces an actionable fault while queued data remains subject to capacity/age limits. Never disable certificate validation. The lifecycle defaults above apply; exact credential reload/recovery and retry classification remain design work.
- Permanently rejected records enter a bounded quarantine with an inspectable reason. Define an explicit rejection/loss record and a recovery protocol so one bad observation cannot silently disappear or indefinitely block unrelated history. A rejection is not an acknowledgment of observation retention.
- On recovery, report current adapter health promptly and drain historical observations at the bounded rate. Distinguish reachable, delivering backlog, and caught up. A recent heartbeat does not make historical gaps complete or old frames fresh for calibration.

When capacity or age limits require reclamation, remove acknowledged records as the first priority, then remove redundant, unchanged status checkpoints where doing so preserves necessary context. If that is insufficient, evict the oldest unacknowledged observation groups with explicit loss intervals, reason, and available counts. Preserve context dependencies where possible; affected retained transmissions become incomplete and ineligible for advice rather than inheriting guessed context. Eviction is explicit local loss, never successful delivery or a central acknowledgment.

Loss recording, eviction, and checkpoint movement require crash-safe transactions. The ordinary ingest rule still requires durable spooling as a prerequisite for source-checkpoint advancement. If an explicit discard path is needed to continue beyond unavailable/oversize source data, it requires a durably recorded loss decision and a separately specified recovery rule; never advance as though the discarded observation has retained evidence. If loss bookkeeping cannot be persisted safely, stop advancing source checkpoints and expose degraded collection when possible. No queue failure authorizes stopping transmission, restarting services, changing logging policy, or interrupting the existing Pico USB collector.

The 512 MiB total must account for journal/WAL files, metadata, quarantined records, and transient storage-engine space; it is not merely a payload-row limit. Implementation requires a defined enforcement mechanism for the limit and free-space margin. The 64 MiB reserve is a planning allocation, not proof that an arbitrary disk-full event permits another durable write. Queue format, physical accounting, reserve subdivision, memory bounds, fsync/group-commit policy, and crash recovery remain open engineering choices.

Use a separate PostgreSQL database outside the applications' private settings, scheduling, and recovery storage. The collector has scoped write access; Grafana has read-only access to analytical views. PostgreSQL is the proposed initial storage choice because it supports the relational associations and Grafana queries required here. TimescaleDB, InfluxDB, and a second log database are not initial requirements.

Grafana queries retained local data rather than issuing public upstream queries on every dashboard refresh. Its PostgreSQL integration supports time series, tables, variables, and annotations: [data source documentation](https://grafana.com/docs/grafana/latest/datasources/postgres/) and [annotations](https://grafana.com/docs/grafana/latest/datasources/postgres/annotations/).

## Existing inputs and limits

| Input | Available information | Limit to preserve |
| --- | --- | --- |
| Pi runtime events and snapshots | Start, completion, failure, cancellation, skip, mode, frequency, station identity, advertised power, frame information, backend, and correction provenance | Live events are not a replayable, complete transmission archive; event timestamps are not independent RF measurements |
| Pi native journal | Existing application events and imported Pico USB records, with journal receipt metadata | Retention depends on host policy; rotation and disabled collection can remove history |
| Pico operations and job status | Current accepted job, nominal frequencies/duration, clock state, output observation, and bounded terminal outcomes | Terminal history defaults to eight records and a one-hour TTL; polling can miss transitions |
| Pico USB ARM diagnostics in the pinned planning baseline | The earlier `TX_TIME`, `TX_LOCATION`, and `TX_CORRECTION` records described accepted job context | The current Pico candidate removes that emitter. History cannot depend on these records for a current frame. |
| Pico USB lifecycle logs | Job/clock state changes, boot identity, origin sequence, monotonic/UTC timestamps, and drop counters | Bounded queues, filtering, disconnects, and rate limits prevent a lossless-history claim; generic job-state text does not itself contain a job ID |
| wspr.live spots | UTC, callsigns, locators, reported frequency, SNR, drift, advertised power, distance, band, mode, receiver version, and available upstream identity | Delayed, duplicate, erroneous, or corrected records are possible; a spot does not identify a physical transmitter by device ID |

The USB and diagnostic UDP descriptions above refer to the pinned planning baseline. The delivered Pico History producer uses separate authenticated completion receipts over Station Wi-Fi. Its WSPR frame fields are described under [required Pico WSPR frame evidence](#required-pico-wspr-frame-evidence).

Configured dBm and drive settings are not measured RF power. Nominal frequencies and selected corrections are not independent RF measurements. Pi support-bundle temperature, throttling, and core-voltage snapshots are not continuous telemetry or transmitter supply measurements. Periodic health sampling and new sensors are outside initial scope.

Source references:

- [Pi runtime events](https://github.com/WsprryPi/WsprryPi/blob/44b7e4c10c252b1d9216ad5e8681a4507b1519af/src/scheduling_runtime.cpp), [runtime snapshot](https://github.com/WsprryPi/WsprryPi/blob/44b7e4c10c252b1d9216ad5e8681a4507b1519af/src/scheduling.hpp), and [snapshot serialization](https://github.com/WsprryPi/WsprryPi/blob/44b7e4c10c252b1d9216ad5e8681a4507b1519af/src/scheduling_websocket_status.cpp).
- [Pi local control and observation boundaries](https://github.com/WsprryPi/WsprryPi/blob/44b7e4c10c252b1d9216ad5e8681a4507b1519af/src/application_control/README.md), [existing spot fetcher](https://github.com/WsprryPi/WsprryPi/blob/44b7e4c10c252b1d9216ad5e8681a4507b1519af/WsprryPi-UI/data/fetch_spots.php), and [UDP logging contract](https://github.com/WsprryPi/WsprryPi/blob/44b7e4c10c252b1d9216ad5e8681a4507b1519af/docs/development/udp-logging.md).
- [Inspected Pico transmission records](https://github.com/WsprryPi/WsprryPico/blob/05cc90d67442c536f1cf7bee74a94914ad032c23/src/logging/transmission_record.hpp), [job service and history limits](https://github.com/WsprryPi/WsprryPico/blob/05cc90d67442c536f1cf7bee74a94914ad032c23/src/wtp/job_service.hpp), and [USB logging contract](https://github.com/WsprryPi/WsprryPico/blob/05cc90d67442c536f1cf7bee74a94914ad032c23/engineering/development/usb-logging.md).

## Shared analytical model

Initially, shared means collector adapters translate existing observations into one analytical model. Each adapter must supply the evidence required for its source. The Pico producer has an explicit per-frame reporting requirement. The following records are conceptual; exact schemas, indexes, and bounds belong to slice A.

| Record | Proposed contents |
| --- | --- |
| Station | Stable device identity, Pi/Pico kind, display name, hostname history, and explicit callsign association periods |
| Station configuration | Dated revision for an executor and RF output path, covering site, antenna, RF chain, time source, frequency reference, and provenance |
| Collector metadata | Operator path mappings, observed selector and reference state changes, and optional instrument readings, linked by physical frame key or effective time and scope |
| Source observation | Original bounded payload, source/carrier, trust classification, device/boot identity, sequence or journal cursor, event time, receipt time, and parser version |
| Transmission | Confirmed successful completion bound to executor/execution, available accepted mode/frequency/station fields, advertised power, backend, frame context, qualified timing, and minimal provenance |
| Calibration evidence | Separate available execution-bound frequency/correction chain, reference/configuration epochs, and field-level evidence; missing evidence prevents advice without suppressing a supported completion |
| Transmission evidence | Minimal completion evidence and supporting execution/context observations; non-completed states are bounded internal evidence where necessary, not Grafana transmission rows |
| WSPR frame | Individual frame and UTC slot, linked to its parent transmission or two-frame plan |
| Spot | Upstream identity/provenance, UTC, transmitter/receiver identities and locators, frequency, SNR, drift, power, distance, band, and mode |
| WSPRDaemon observations | Optional per-receiver decode details and a separate time series of receiver noise, with their source identities, units, and collection coverage |
| Spot association | Candidate frame, matching evidence, matcher version, and matched, ambiguous, or unmatched result |
| Collection coverage | Connected/disconnected intervals, known drops, journal loss, failed or capped upstream windows, and reconciliation progress |

Preserve exact source nanoseconds alongside database timestamps, with an explicit representation that cannot overflow or lose precision. Keep monotonic times scoped to their origin boot. UTC-unavailable events retain null UTC; receipt time is not substituted as an exact event time. Clock changes must not create invented durations or cross-boot ordering.

Keep raw observations sufficient to rebuild derived projections. Bound payload sizes and retained fields, exclude credentials and unrelated private state, and preserve provenance when reconciling repeated or corrected upstream observations. Implementation requires verified stable source IDs for upserts and a correction-revision retention policy.

Existing origin identity, boot, sequence, and journal cursor can support deduplication, but they have different meanings. Sequence gaps alone do not prove transport loss because filtering also advances origin sequence. Separate positive drop evidence from unavailable coverage.

### Dated station configurations

For stations that elect to describe their wiring, keep one effective history per physical executor and RF output path. Record an immutable revision ID, inclusive effective start, exclusive effective end (open for the current revision), clock domain, entry time, and evidence source. Operator calendar entries use UTC. An observed wiring change may instead use a device’s monotonic clock and boot. An operator records a change once. Associate a frame using its execution time and path, including when it arrives days later. A gap, uncertain boundary, or conflicting revision leaves the association unresolved. A historical correction retains the prior revision and identifies affected associations so they can be rebuilt.

Record the site locator with its precision and origin, antenna type, height above ground with units, orientation or polarization, transmitter and amplifier models, filters and output path, and software or firmware version when known. Record the UTC time source and RF oscillator reference separately. Associate lock, holdover, or an uncertainty estimate with a frame only when an observation supports it at that time. Keep any bench power measurement with its date, band or frequency, units, instrument, and measurement point. The encoded WSPR power belongs to the individual frame. These records can be entered from existing station or bench notes.

HamSCI's 2023–2024 Gladstone challenge retrieved WSPRnet spots and separately requested antenna and station details. A future operator-selected campaign export could combine the relevant configuration revisions, completed frames, reception associations, and coverage gaps for a stated UTC interval. HamSCI's research archive already draws on WSPRnet. Campaign submission and publication would require a separate decision. [Gladstone challenge rules](https://hamsci.org/gssc-rules) and [HamSCI Amateur Radio Signal Report dataset](https://spase-metadata.org/HamSCI/NumericalData/HFRadars/AmateurRadioSignalReport/AmateurRadioSignalReport.html).

### Collector-side frame metadata

**Station metadata is off by default.** With ordinary frame collection enabled, a station can leave wiring blank and install zero switch, clock, or sensor reporters. History still collects Pi and Pico completions, matches eligible spots, and shows the ordinary timeline and reception charts. An operator can add a fixed antenna later, or enable a single measurement independently. An unconfigured source has no polling, alerts, or effect on collection health. An enabled source that goes silent affects only its own coverage and dependent fields. The entry and reporting workflows below are proposed History features.

#### Enter station wiring once

Use the planned interactive History administration command `wsprry-history wiring` on the collector host. Select the enrolled station and the **physical transmitter** from its list, choose a transmit channel or band, enter a filter or antenna name as applicable, and enter the UTC time the wiring took effect. Offer “from now” for a new installation and allow a known date from station notes. Show the dated mapping for review and save it as an operator entry. History assigns stable path and revision IDs internally. A fixed 20 m dipole takes one entry and needs no software on the antenna or switch.

For a switched installation, select the observer and its channel (for example, the switch controller’s GPIO17), then enter what each observed level selects. If GPIO17 identifies only the 20 m filter, enter only that filter. To distinguish two antennas downstream, add the actual antenna selector and its level-to-path mapping when available. This entry describes wiring and grants no GPIO access. To record a rewire, select the existing route and enter its replacement and effective UTC. To correct an earlier entry, select that revision and correct its effective time or mapping. Preserve both revisions, the operator, and the entry time. A station can stop here.

#### Record device time first

A frame, switch edge, RF-reference change, and temperature sample can be associated on one monotonic timebase even when UTC is unavailable. Retain the clock owner, clock kind, boot or clock epoch, original ticks and units, event meaning, timestamp uncertainty, and observation ID. Use acquisition or effective time. An adjustable wall clock needs its own continuity evidence. The collecting Pi’s timestamp for a Pico packet describes arrival on a different clock.

For example, if a Pico observed the antenna switch at uptime 350 s and began the next frame at 361 s in the same boot, the ordering survives an offline upload. Assign a whole-frame antenna only when the switch state and applicable wiring are known throughout that frame. The wiring revision itself must be valid on that timebase or explicitly bound to the execution. A UTC-dated installation still needs a UTC enclosure. Apply the same rules to an RF-reference monitor. For temperature, require a registered instrument at the oscillator and a fresh sample at acquisition; include elapsed-clock and acquisition error in freshness near the cutoff. On a native Pi the prelaunch admission and post-cleanup timestamps can conservatively enclose the frame when callback delivery lags launch.

When the Pi or Pico itself selects an output, use a retained frame key or qualified local command time when available. A successful command identifies the requested output level. Station wiring gives that level its filter or antenna name. To describe the physical antenna for the whole frame, account for relay settling and any intervening switch or loss of coverage; record physical readback separately when available. A scheduled switch time alone describes intent.

A separate clock observation may arrive before or after the frame. Retain that observation under its own identity and revision, keyed to the clock owner, boot, validity interval, and uncertainty. Rebuild UTC dates and cross-device associations when it arrives or is corrected. Keep the original ticks and same-clock associations available even when UTC qualification is missing or disputed. A Pico counter, a Pi counter, and counters across reboots are distinct. A Pi operating-system boot or a different producer session requires a proven binding to the clock epoch used by the frame. A PC monitoring a Pico switch can also report against an exact frame key when it knows the binding.

#### What the current transmitters actually expose

Device time is sufficient to order two observations from the same clock epoch. Assign a fact to the individual frame only to the extent its source supports. Both major-1 completion interfaces work with this enrichment disabled.

| Source | What History can associate without UTC |
| --- | --- |
| Pi band selector | The native terminal carries `terminal.selector` on its executor, producer boot, run, and frame index. A successful write records `{"state":"selected","gpio":17,"high":false}` for GPIO17 asserted low. An unused selector records `none`. An unverified assertion records `unknown`. No Debug journal or separate reporter is required. |
| Pi RF reference | A confirmed GPIO-backend `read` terminal can carry `context.correction.value.committed_gpio.value`, including the selected clock `parent` (when known), nominal parent rate, correction mode, effective ppm, and optional `reference_observed_utc_s`. Use the existing executor, producer boot, run, and frame key directly. The UTC field dates a provider snapshot. Two different parents establish the selections for those two frames. The switch time between them and external oscillator or GPSDO lock remain unknown. Pi Si5351 configuration and failure diagnostics can name the XA source (`crystal` or `external_tcxo`), but its native terminal supplies no committed GPIO parent or physical reference-change event. |
| Pico filter/antenna selector | Both RF engines preserve the ID of the filter whose pads passed activation verification. Each major-1 WSPR completion carries its own selector, even after cleanup, offline buffering, and retries. The Pi commits it before ACK. `read_pico` projects `completion.frame.selector` with state `selected` and `filter_id` 1–5, `none`, or `unknown`. Earlier stored frame receipts replay with unknown selector. |
| Pico RF reference | A retained same-device, same-boot `si5351` response can identify the boot-configured XA input (`boot_active.reference_source`). A saved replacement can be pending restart. When populated, `runtime.reference_measurement` dates a loopback measurement with `start_raw_ns`, `observed_raw_ns`, endpoint uncertainty, and plan generation. Compare its acquisition window and age to the frame’s local start. Preserve its frequency as a preceding measurement. The transmitter pauses the loopback for preparation. Output enable/disable times date output commands, and `clock_reference_observed_raw_ns` dates a clock-discipline input sample. None dates a physical RF-input change. |

**Mapping the completed selector.** Keep the raw selection even with all station metadata disabled. When the operator enters wiring, map the physical executor plus GPIO number and electrical level on the Pi, or executor plus filter ID on the Pico, to the version of the wiring applicable to that frame. A Linux GPIO number and a Pico filter ID belong to different namespaces. A late wiring entry or corrected installation time recomputes the selected antenna without changing the immutable completion. A UTC-dated rewire still needs a qualified frame enclosure. Report the mapped selection separately from verified physical contact throughout RF. A shared filter, an ambiguous wiring revision, or a missing mapping leaves the antenna unknown and preserves the spot match. A fixed antenna can still use the independent fixed-route rules below. The verification fixtures include a native two-frame simulated transmission with GPIO 17 asserted low through the test GPIO driver and a durable Pico replay with filter IDs 2 and 5 on successive frames. Both fixtures use the production History readers.

**Optional Pi journal detail.** Bind the journal origin ID to the native executor. The logger’s random `WSPRRY_ORIGIN_BOOT` and the observation stream’s random `producer_boot` are independently generated. A collector can independently bind the observed socket peer and stream to the same Linux boot, monotonic clock domain, and service invocation as the journal writer (for example using trusted journald `_BOOT_ID` and `_SYSTEMD_INVOCATION_ID`). Without that binding, keep the command as an unassociated journal observation. With a supported bound on command-to-sink delay, place the possible command interval against each frame’s admission and terminal ticks. Report a command within one unambiguous bracket. Debug logging supplies no such delay bound by itself. The start callback records History start before asserting the selector. A point within the bracket cannot establish that the antenna was selected before RF began. A whole-frame path additionally needs valid wiring, known settling, and continuous state coverage. A failed write, disabled drive, release, logger overflow, or missing journal coverage cannot establish that state. Retain filtered evidence only when optional collection is enabled.

**Using Pico observations.** The current Pi receipt archives the compact completion. Historical control responses require their own retained copy from an authorized source. Use the selector preserved on the completion for the historical frame. A later live poll describes the current filter. Match a retained response’s `target.device_id` and `target.boot_id` to the physical Pico and boot in `read_pico`. For GPS-based automatic correction, an `rf-calibration` response can include `selection.prepared_input.job_id`, the input’s `observed_raw_ns`, the policy’s `selected_raw_ns`, and `selection.prepared_ppb`. If exactly one confirmed occurrence has that job in scope, retain the prepared correction for that frame. A next-job candidate, an unbound manual setting, or a reused job ID cannot supply it. Retained USB `GPS_COUNT` records can describe a coherent loopback counter sample with raw tick, uncertainty, plan, and capture ID. Neither a count nor the prepared correction proves physical reference identity or a lock transition. Same-boot relative ordering survives late delivery. Oscillator temperature still requires an actual sample at the oscillator.

The [device evidence fixtures](../../tests/spot_matching/device_evidence.py) and [Pi/Pico cases](../../tests/spot_matching/metadata_cases.py) exercise source-shaped examples against captured frame brackets. Producer evidence is in Pi `src/band_gpio_selector.cpp`, `src/LCBLog/src/lcblog.cpp`, `src/logging.cpp`, and `src/history_observation_context.cpp`, and Pico `src/rf/pio_dma_sink.cpp`, `src/rf/si5351_engine.cpp`, `src/network/api.cpp`, `src/rf/si5351_observation.cpp`, and `src/standalone/frequency_policy_engine.cpp`. The existing same-clock switch and RF-state interval fixtures represent independently supplied observations. A station with only the normal completion records can leave those fields unknown.

#### When a fixed antenna can be resolved without a reporter

One dated wiring entry is enough when existing records establish that the whole frame fell within that entry’s effective period. Match the assigned physical transmitter and channel or band, check each half of a pair separately, and allow for the clock error at both ends. For example, a frame bounded to 11:58–12:01 UTC can use a dipole installed at 11:00 and connected throughout that period. If the installation time is corrected to noon, the same evidence leaves the antenna unknown. A coarse interval is sufficient for wiring even when exact RF start and stop are unknown.

| Source in the current candidates | UTC evidence available without an antenna reporter |
| --- | --- |
| Native Pi, local major-1 `read` | The confirmed terminal retains `terminal.context.accepted_observed` from admission before launch, optional `terminal.start_observed` from the start callback, and `terminal.terminal_observed` after cleanup. Each observation can carry separate Linux realtime and monotonic samples with `ns` and `resolution_ns`. Use the admission realtime minus its supported UTC error as the earliest bound and the terminal realtime plus its supported error as the latest. Check the same executor, producer boot, run, frame index, and monotonic order. This bracket also works when the start callback timestamp is unavailable. The callback can lag RF onset. |
| Pico, Pi’s major-1 `read_pico` | The durable receipt supplies the Pico identity, boot and occurrence, the frame’s `planned_start_utc_ns`, optional `start_monotonic_ns`, and `end_monotonic_ns` at the terminal. For WSPR, `duration_ns` is the nominal 110.592-second waveform duration. The record contains no observed UTC execution endpoints or clock mapping. The Pi receipt table stores the publication position and authenticated payload without a UTC arrival timestamp. A buffered or replayed completion can arrive much later. The bare receipt therefore leaves a UTC-dated fixed antenna unresolved. |

**Native Pi clock quality.** Use the host clock when retained station timing evidence bounds its UTC error for the relevant observations. Linux clock resolution describes timestamp granularity. It provides no bound on the Pi’s UTC offset. Compare realtime and monotonic ordering, account for sampling uncertainty, and widen the bracket for any documented clock correction. An unbounded clock step, missing endpoint, or unknown accuracy leaves the association open unless another qualified bracket is available. The admission and post-cleanup observations bound execution for this purpose only. Source locations in the Pi candidate are `transmitter_start_async` in `src/transmitter_runtime_bridge.cpp`, `Store::admit`, `Store::started`, and `Store::terminal` in `src/history_observation.cpp`, and the terminal serialization in `src/history_observation_protocol.cpp`.

**Retained USB GPS pulses.** On a GPS-equipped Pico, the existing Debug-level USB logger can emit `GPS_PPS`. The Pi USB importer writes the Pico ID, origin boot, collector, profile, origin sequence, drop count, and original message to its service journal. The message itself supplies pulse sequence, adjusted `raw_ns`, `utc_ns`, and `admitted`. The outer origin UTC may be empty; the outer monotonic timestamp dates logging and `WSPRRY_RECEIPT_US` dates arrival at the Pi. This path is optional. Both ends must already have admitted Debug records and the journal must still contain them. Ordinary UDP diagnostic export excludes these pulse records. Existing USB time refresh keeps status and uncertainty but does not archive the paired timestamps for historical replay.

For a UTC-dated fixed antenna, select retained USB records from the authorized collector/profile and the exact physical Pico and boot on the completion. Require a qualified receiver edge-to-UTC-second association, applicable validity period, and independently supported error for pulse placement. Use an admitted pulse certainly before or at the observed monotonic start and another certainly after or at the monotonic terminal. Expand the two pulse UTC times outward by their errors. One wiring revision covering the resulting interval establishes the fixed antenna. This coarse enclosure supplies neither exact launch UTC nor the RF-off time. Preserve the qualification revision and the origin record IDs used. The [USB pulse fixture](../../tests/spot_matching/usb_pps.py) uses a continuous run of admitted, sequential pulses one UTC second apart with increasing raw times and stable drop count. It withholds the join for a missing side, a gap, conflicting copies, or a clock discontinuity. The numeric error in the test is a fixture assumption. Neither `admitted=1` nor the cycle counter’s `GPS_COUNT.error_ns` supplies the receiver’s UTC error.

**What remains unknown.** These pulses can date a frame or an independently observed change. A `CLOCK_STATE` transition describes UTC synchronization or holdover. Neither that transition nor a PPS pulse identifies an antenna selection, establishes which RF oscillator was in use or when it changed, or measures oscillator temperature. A fixed antenna still needs its wiring entry. A switched antenna or RF-reference change needs evidence from its owner, such as a dated operator record, monitored transition, or bound readback. Oscillator temperature needs an actual reading at the relevant measurement point. A Pi CPU temperature or a correction value supplies a different quantity. Leave each missing field unknown independently and preserve ordinary completions and spot matches.

**Independent enclosure.** A station can also use two existing, trustworthy UTC observations tied to the same physical frame: one known to precede execution and one known to follow confirmed cleanup. For example, a timestamp recorded before dispatch of the exact job can supply the lower bound, and a timestamp recorded while reading its authenticated completion can supply the upper bound. Apply both clocks’ error bounds. The current Pico sender reports standalone-local jobs, so its enrolled Pi cannot assume it dispatched the job. A Pi read or HTTPS upload time alone supplies at most an upper bound. Never derive the missing lower bound by subtracting the nominal duration from receipt time or by treating the scheduled UTC slot as observed launch.

The [fixed-antenna fixtures](../../tests/spot_matching/verify.py) derive each native Pi enclosure from its captured admission and terminal timestamps with an explicitly assumed host clock error of 5 µs at each endpoint. The Pico cases leave UTC-dated wiring unresolved for a bare receipt and exercise a qualified mapping and a coarse enclosure built from synthetic USB journal records in the importer’s format. Both cases check completion counts and spot matches. The [captured producer pages](../../tests/spot_matching/captures.json) show what `read` and `read_pico` actually export. History should retain the source observations and uncertainties used for any real enclosure. If the enclosure crosses a wiring change, two revisions compete, or timing evidence is insufficient, leave the antenna unknown and preserve the completion and its eligible spot matches. This is a collector-side rule using the current compact Pico major-1 completion.

#### Send observations from an existing Pi or PC

An operator who wants live enrichment enables only the desired reporting source. On the Pi or PC that already knows the switch state, reference status, or sensor value, its existing driver or script calls the proposed local command `wsprry-history observe` with one structured record on standard input. Select the transmitter, source, and allowed channels or instruments once at enrollment. For a sensor, register its instrument ID, measurement point, quantity, units, and effective dates in History. The reader can then report using local names. An administrator can authorize a separate PC to report just those measurements for that station using its own scoped credential. The enrolled Pi keeps ownership of Pico completion receipts.

Each reader supplies a stable observation ID and revision. A manual submission can have the tool assign the ID and return it for later correction. The reporting command hands the record to the local History forwarder for durable queuing. The forwarder supplies the enrolled identities and delivers records in bounded batches over the planned authenticated outbound HTTPS ingestion path. It retries the same observation IDs after an outage until History acknowledges durable storage. Only the forwarder needs the delivery credential. The central collector checks the reporter’s allowed target and source, retains the original record in PostgreSQL, and recomputes affected joins. Keep optional traffic within a separate budget so a failing or noisy sensor cannot displace frame receipts.

| Source | What its reader submits |
| --- | --- |
| Switch | The observed channel, level, effective time, timing uncertainty, and whether the evidence is a commanded position or physical readback. Report an initial state when known, subsequent transitions, and how far the source can attest uninterrupted coverage. The reader can report a covered-through UTC time for its continuous event stream, scoped to its source boot or session. End coverage at a disconnect, restart, or missed event until state is observed again. |
| UTC clock or RF reference | Identify the clock or oscillator being described, its source, lock or holdover state, effective time, uncertainty, and coverage. Report UTC and RF reference as separate channels. For a device clock mapping, include the clock owner, its boot ID, the valid monotonic interval, and the corresponding UTC offset and uncertainty. A PC’s own clock status describes that PC unless a recorded binding establishes its relationship to the transmitter. |
| Sensor or power meter | Instrument ID, quantity, units, value, acquisition time or integration start and end, and timestamp uncertainty. Identify forward and reflected power separately. For a point sample, the start and end are equal. |
| Direct frame observation | When a source knows the exact frame, submit its full physical frame key, the value, its observation time, and what phase it describes. A correction applied at execution and uncertainty measured at arm time are distinct facts. |

For example, a switch script can submit `{"id":"edge-317","revision":1,"kind":"switch","channel":"GPIO17","level":"low","effective_utc":"2026-11-29T12:01:55Z","uncertainty_ns":1000000,"evidence":"readback"}` under its enrolled source and transmitter. That record establishes an edge. To carry the position across a later frame, the source must also attest coverage through the frame. A correction to the edge reuses `edge-317` with revision 2 and the corrected effective time. These are illustrative History inputs. The Pico sends its existing compact major-1 completion over UDP to the enrolled Pi, which durably receives and acknowledges it. The station helper reads native Pi frames with `read` and Pico frames with `read_pico`, and the station forwarder delivers them to History over HTTPS. Neither transmitter needs a History database identifier.

#### Join observations in PostgreSQL

The following are logical database keys and join rules for the implementation. History can assign an internal `frame_id` for references while enforcing uniqueness on each producer’s full physical key. Each half of a pair gets its own row.

| Record | Lookup key and time rule |
| --- | --- |
| Physical frame | Native Pi key: `(pi, executor_id, producer_boot_id, run_id, frame_index)`. Pico key: `(pico, physical_pico_id, pico_boot_id, execution_occurrence)`. Keep the forwarding station, Pico assignment, receipt sequence, and delivery ID as separate provenance. Use the frame’s own planned UTC slot for spot matching. |
| Submitted observation | Unique revision key: `(reporting_source_id, observation_id, revision)`, where the reporting source is scoped to the enrolled station. Store effective or acquisition time, its clock and uncertainty, and `received_at_utc` separately. Identical retries count once. Conflicting bodies at the same revision keep the affected enrichment unresolved until a higher revision resolves it. |
| Frame-specific fact | Resolve the exact producer key to `frame_id`, then associate the observation revision, quantity, and phase. Store the originating evidence and reason. A report can wait for its frame to arrive. |
| Wiring and switch state | Find the dated wiring revision by station assignment, executor family and ID, and transmit channel or band. Its effective interval must cover the observed frame including uncertainty, on the same clock and boot or after a qualified time conversion. An open end denotes the current wiring. For a switched path, also match the configured reporting source and selector channel, its continuous observation period, and the level in effect for the entire frame. A known filter can resolve while the antenna stays unknown. |
| Clock and RF reference | Match the configured clock or reference identity, its owning source and applicable executor, and the state interval covering the frame. Convert monotonic times only with a mapping for that clock owner and boot, valid at the timestamps being converted. Launch offset uses observed start UTC minus that frame’s planned start UTC. Whole-frame joins require valid coverage through the end in the chosen time domain. A planned slot alone cannot date an observed switch or reference state. |
| Temperature and RF power | Look up the instrument by `(registration_authority_id, instrument_id)`. Its dated registration must cover the entire acquisition interval and match the executor or resolved path, measurement point, quantity, and units. For oscillator temperature use the latest unambiguously ordered eligible sample at or before observed start whose worst-case age meets the configured freshness window. Retain sample age. For power require the sample’s entire uncertainty interval inside a separately observed, frame-bound on-air interval on that path. Terminal cleanup or advertised dBm cannot establish measured power. |

For example, if frame one ended at 12:01:51 UTC, the antenna switched at 12:01:55, and frame two started at 12:02:01, continuous switch evidence can assign the first antenna to frame one and the second antenna to frame two. The same rule applies whether those are native Pi or Pico frames. A report delivered tomorrow still joins at 12:01:55. If a corrected effective time puts the switch inside frame two, recompute its association and show its whole-frame antenna as unresolved. Preserve the completion, the filter when known, and any independently matched spots.

Retain pending observations within the documented retention window. On late delivery, correction, or a coverage gap, rebuild affected associations using the physical frame key or the affected source, executor, and effective interval. Keep the observation and wiring revisions used and the reason for a missing or ambiguous result. Removing an optional reporter ends future coverage and preserves previously supported history.

The [collector join fixtures](../../tests/spot_matching/metadata_cases.py) exercise the same rules on both completed frames of captured native Pi and Pico pairs. Launch offset uses the clock mapping at observed start. Whole-frame associations require coverage through the frame, and timing uncertainty can leave the order of two observations unresolved. Sensor registration must cover the acquisition interval, including its timing uncertainty. Observations that disagree under the same source ID and revision remain disputed until a superseding revision resolves them. A disagreement between copies of the producer’s completion holds that frame out of enrichment. Replaying deliveries in a different order preserves the result and its supporting evidence.

### Frequency provenance requirements for advisory analysis

Define the frequency chain in slice A and retain available execution-bound context in slice C, with consensus analysis scoped to slice E. For each field, classify its evidence as accepted/requested, backend-reported realization, current observation, derived value, or unavailable. Software realization is not a measured RF frequency. Do not reconstruct an execution-bound accepted value from unrelated configuration or infer an unavailable realization from a nominal request.

| Frequency-chain element | Required distinction |
| --- | --- |
| Dial and audio offset | Preserve their individual values and convention, rather than treating a field named frequency as necessarily an RF center |
| Random placement | Preserve the placement actually selected for that frame/plan, not merely the random-placement enablement setting |
| Requested waveform | Preserve the nominal RF center and requested tone frequencies or an exact reconstructible waveform convention/version |
| Backend realization | Retain available per-event synthesis adjustments, realized tone frequencies, and quantization; mark absent observations unavailable |
| Selected correction | Preserve manual, automatic, intrinsic, and residual components where applicable, their composition rule, units, source, generation, and the execution-frozen result |
| Execution binding | Bind the chain to executor, boot, backend/profile, job/frame, configuration revision where available, and correction/reference epoch |
| Decoder/upstream convention | Preserve the validated reported-frequency reference, units, precision, and decoder/source versions used to derive a comparable residual |

The inspected Pi WSPR snapshot exposes a dial frequency and placement offset; the inspected Pico accepted-frequency presentation is populated from requested event frequencies. Neither is automatically the backend-realized RF-frequency baseline. Slice A must prove which supported observations can retain the required chain and identify gaps. Existing reception charts and confirmed-completed timelines remain useful when calibration provenance is missing; those records are ineligible for configuration advice. Any new producer interface needed to close a gap requires a separate scope decision.

## Provisional storage estimates and proposed retention

These estimates are provisional planning assumptions, not measurements of an implemented collector or a qualified capacity allocation. Assume 1–3 KB per retained spot and 5–15 KB per transmitted WSPR frame's history allocation, including associated raw evidence and database indexes. Count individual frames, including each frame of a two-frame plan. Use decimal units: 1 KB = 1,000 bytes, 1 MB = 1,000,000 bytes, and 1 GB = 1,000,000,000 bytes; annual estimates assume 365 days of continuous operation.

| Per-station example | Transmitted frames/day | Average reports/frame | Spots/day | Estimated storage/day | Estimated storage/year |
| --- | --- | --- | --- | --- | --- |
| One frame every ten minutes | 144 | 20 | 2,880 | 4–11 MB | 1.3–3.9 GB |
| One frame every two minutes | 720 | 50 | 36,000 | 40–119 MB | 14–43 GB |

Estimate daily storage as `(frames × reports per frame × retained bytes per spot) + (frames × retained bytes per frame history)`. Receiver report volume is a major variable. Operating on multiple bands does not multiply these estimates unless it increases the total frame or report count. An illustrative three-station deployment at the ten-minute rate would retain approximately 4–12 GB/year under these assumptions; this is not an assertion about the enrolled fleet's actual activity.

Retaining every status poll can dominate storage: a 2–5 KB snapshot every five seconds produces 17,280 snapshots/day, approximately 35–86 MB/day or 13–32 GB/year per device, even while idle. This overhead is additional to the frame/spot estimates when stored separately; avoid counting shared raw evidence twice. Prefer retained state changes and periodic checkpoints, with a short rolling retention window for repetitive raw polls. The station adapter's provisional unchanged-state checkpoint cadence is five minutes; exact coalescing and event-context preservation remain design decisions. Central raw-poll retention applies only to observations actually collected and does not require forwarding every station poll.

The estimates exclude backups, replication, PostgreSQL write-ahead logs, temporary imports, maintenance headroom, optional WSPRDaemon per-receiver decodes and noise series, and any additional reference-beacon collection. Advisory consensus results should be small relative to their supporting spots and execution context. Storage qualification also requires measured result size and evidence-retention cost. Final storage allocation requires measured table/index sizes, observed report volume, and the selected retention policy.

Proposed retention policies, pending confirmation:

| Data class | Proposed retention | Evidence boundary |
| --- | --- | --- |
| Repetitive raw status polls | 7–30 days | Preserve required event/correction context separately with retention independent of raw-poll expiration; polling snapshots are not complete execution history |
| Spots and transmission/frame history | One year initially | Include the observation provenance needed to interpret retained records; establish how expiry affects rebuilding derived projections |
| Station configurations | For the lifetime of dependent frames, comparisons, and retained evidence | Preserve the effective revision and any superseding correction |
| Hourly/daily summaries | Long term | Preserve metric definitions, aggregation versions, and coverage indicators; summaries do not replace raw evidence for frame-level analysis |
| Evidence supporting correction advice | Retain with the advisory result | Preserve the supporting spots, accepted frequency/correction context, cohort, estimator version, and reference evidence where used; an active advisory result must not silently outlive its evidence |

Retention expiration must not silently preserve a claim of full replayability or reproducibility. Automated retention requires defined evidence pinning, deletion dependencies, backup retention, and expired-advisory behavior. These are proposed analytical-data policies only; they do not change journald, application settings/recovery retention, or Pico storage.

## Spot collection

Select wspr.live `wspr.rx` for ordinary WSPRnet-derived reception coverage, plus separately budgeted direct WSPRdaemon `wsprdaemon.rx_ext` queries restricted to the approved SigMonD receiver roster for richer receiver-specific evidence. The SigMonD requirement is not satisfied by a generic WSPRnet callsign list. Both paths are fixed, explicit source roles, not automatic provider fallback. Preserve `provider=wspr.live`, the exact source table, query/observation time, source ID where valid, parser/schema revision, and raw approved fields separately from the original reporting receiver. Direct WSPRnet integration, scraping, unapproved WSPRdaemon datasets/receivers, mirror switching, and automatic provider fallback are outside this path. Direct SigMonD/WSPRdaemon access is limited to the named extended-spot role and must pass its own access, schema, load, and identity gates. The existing Pi spot display/cache is not a historical ingestion pipeline.

The [wspr.live documentation](https://wspr.live/) describes `wsprdaemon_spots` and `wsprdaemon_noise` as additional datasets whose reports overlap the main table. Do not assume those mirrors preserve every field or its precision. A read-only schema inspection on November 29, 2026 found mirror `wspr.wsprdaemon_spots` has `receiver`, `seqnum`, `mode`, and `freq Float32`, whereas direct `wsprdaemon.rx_ext` has `receiver`, `id UInt64`, `version`, `rx_status`, and `frequency_mhz Float64` as well as integer-Hz frequency. This verifies schema shape only, not source freshness, completeness, physical reference quality, units, or sub-Hz accuracy. Qualify original units and parser precision against actual documented source semantics. Noise series and additional datasets remain optional and are not required for core completion charts.

Proposed defaults, pending confirmation:

- Enroll explicit callsigns, association periods, and relevant bands; do not collect the full worldwide archive.
- Poll approximately every two minutes with overlapping UTC windows and a shared upstream request budget across all stations.
- Reconcile a bounded recent 24-hour window for delayed reports, with explicit historical backfill ranges.
- Filter queries by time and band, use deterministic pagination or subdivided time windows, and never mark a capped response complete. Resolve dense single-slot windows without silently dropping rows.
- Commit rows and retrieval checkpoints transactionally; restart replay must not inflate counts.
- Apply bounded responses, timeouts, backoff, and clear unavailable states. A failed query must not become a successful zero-row interval.
- Retain upstream record identity where available, plus source namespace and provenance. Repeated retrieval must not collapse distinct receiver reports.

Use the [wspr.live query documentation and changelog](https://wspr.live/) as upstream guidance, revalidated at implementation. It specifies time/band-bounded queries, read-only GET access with `query=`, and documents a 20-request/minute service limit; treat that as a shared ceiling, not a target or permission to exhaust it. Keep a lower configured station-aggregate budget, bounded bytes/rows/time, backoff, and no retry storm. Exporter-specific quotas are a different API and must not be mixed with the selected query endpoint's rules.

Do not assume daily CSV-export reconciliation or a complete historical mirror. The same page's introductory description mentions daily imports while its January 17, 2022 changelog says CSV imports stopped; historical incidents also changed source coverage. Record this contradiction and observed coverage, not an unverified recovery guarantee. Our 24-hour overlap means requerying the selected service's available rows; it cannot repair data the provider never retained. Preserve failed/capped/unavailable intervals and delayed/corrected observations explicitly.

The documented service conditions restrict commercial/profit use and require freely accessible results; verify their application to the selected private/shared dashboard before deployment, seeking operator/provider resolution where necessary. This plan is not a legal determination. Public read access is neither an availability nor completeness guarantee.

### SigMonD receiver evidence and optional WSPRdaemon enrichment

The approved-source design now includes targeted direct `wsprdaemon.rx_ext` spot retrieval for an explicitly enrolled SigMonD receiver set, because the ordinary table and mirror cannot be presumed equivalent for receiver identity or fine frequency representation. Keep the following extended-field research and qualify it before implementation. Receiver noise series, new datasets, and unrelated stations remain optional/deferred; no fleet-wide scan or new telemetry service is included. A WSPRdaemon outage leaves ordinary wspr.live spots usable but marks SigMonD evidence unavailable rather than silently replacing it. Keep source-specific checkpoints, budgets, units, versions, and coverage.

| Public table | Fields to preserve | Interpretation |
| --- | --- | --- |
| `wsprdaemon.rx_ext` | Source row identity where stable, reporter, receiver designator, UTC slot, transmitter, locators, band, raw mode code and its source-specific mapping, decoder/version as supplied, SNR, drift, integer frequency, original `frequency_mhz`, `dt`, raw `metric`, `c2_noise`, `rms_noise`, and overload count | Preserve fractional frequency and its source resolution. The receiver observes the timing offset. Interpret spectral spread only for a verified decoder, mode, field convention, and unit. Keep receiver noise methods distinct and record calibration provenance when available. |
| `wsprdaemon.noise` | Site, receiver, locator, band, UTC sample time, FFT and RMS noise levels, overload count, and ingestion time | Keep an independent receiver series, including intervals without a decode. A noise sample shows that receiver produced a measurement during that interval. Decode opportunity and propagation outcome remain unknown. |

In a single 80 m slot at 00:04 UTC on January 1, 2025, 52 WSPRDaemon report IDs each appeared under multiple receiver designators, with as many as five receivers for one ID. Preserve the full unsigned 64-bit ID, reporter, receiver, UTC slot, band, and original row evidence. Using the report ID alone as a unique key would discard real receiver observations. [Reproduce the single-slot aggregate](https://wd1.wsprdaemon.org/?query=SELECT+count%28%29+AS+repeated_ids%2C+max%28receivers%29+AS+most_receivers_per_id+FROM+%28SELECT+id%2C+uniqExact%28receiver%29+AS+receivers+FROM+wsprdaemon.rx_ext+WHERE+time+%3D+toDateTime%28%272025-01-01+00%3A04%3A00%27%2C%27UTC%27%29+AND+band%3D3+GROUP+BY+id+HAVING+receivers%3E1%29+FORMAT+JSONEachRow)

Preserve each receiver's decode. A reporter may forward its best-SNR decode to WSPRnet while WSPRDaemon retains several receivers at that site. Link a demonstrably identical reception across sources and count it once in combined reception totals. Keep unresolved overlaps explicit and retain per-source counts. A base spot can stand alone. Clock offset, drift, and spectral width describe different measurements.

A bounded 20 m query on November 29, 2026 returned `frequency=14097102` Hz and `frequency_mhz=14.0971022` MHz on the same row. HamSCI's November 23 recorder change corrected whole-hertz rounding and selection of the FST4W spectral-width field. Preserve the original value and parser provenance so historical reports can be reinterpreted. The available digits alone do not establish frequency accuracy. [Extended schema](https://wd1.wsprdaemon.org/?query=DESCRIBE%20TABLE%20wsprdaemon.rx_ext), [noise schema](https://wd1.wsprdaemon.org/?query=DESCRIBE%20TABLE%20wsprdaemon.noise), [WSPRDaemon field definitions](https://www.wsprdaemon.org/fields), [receiver merging](https://wsprdaemon.readthedocs.io/en/latest/description/how_it_works.html), and [HamSCI recorder correction](https://github.com/HamSCI/wspr-recorder/commit/f01b507e15d148e6f69ec9e6f59494511ff94f92).

### Qualified SigMonD receiver roster and additional sources

Maintain a small, explicit, dated receiver roster supplied or confirmed by SigMonD maintainers or station operators. Preserve project membership evidence separately from metrological eligibility. A software version, callsign, recent spot, high SNR, GPSDO label, or agreement with other receivers is not by itself a known-good frequency reference. Match reporting site/callsign and receiver designator to a physical receiver/reference chain for an effective interval; configuration replacement, shared references, and multiple receiver chains remain explicit. If public identity is not stable, use dated approved aliases and retain ambiguity rather than merge by name.

Each entry records roster evidence/provenance, site and receiver identity, supported bands, applicable software/decoder version and precision changes, reference hardware and connection, calibration/verification evidence, uncertainty, lock/holdover conditions, effective/expiry/review times, and states such as candidate, qualified, suspect, expired, or unavailable. Define evidence-validity and acceptance thresholds with the existing slice-E reference and uncertainty gates; do not invent qualification from membership. Preserve unqualified receiver spots for ordinary reception where authorized, but exclude them from reference-supported correction advice. A reference that goes suspect invalidates affected advice without erasing historical raw observations or confirmed transmissions.

No public live receiver-quality registry was established by this review. SigMonD's [station capability guide](https://github.com/HamSCI/sigmond/blob/main/docs/scientist/station-capabilities.md) distinguishes reference/timing assumptions and warns that PPS monitor statistics are not metrology evidence; its [PSWS heartbeat specification](https://github.com/HamSCI/sigmond/blob/main/docs/PSWS-HEARTBEAT-SPEC.md) explicitly describes a proposal, not an implemented public feed. Do not build on an assumed heartbeat/status API or treat a timing tier as proof of frequency-reference accuracy. Start with operator/project-confirmed roster evidence; missing or stale lock/calibration evidence leaves advisory qualification unavailable.

| Additional source | Bounded role | Gate |
| --- | --- | --- |
| SigMonD project/operator reference records | Initial dated receiver identity and qualification evidence; manual import with provenance is sufficient | Explicit receiver list, permitted evidence access, physical reference chain, interval/uncertainty and validity rules |
| Direct WSPRdaemon extended spots | Targeted receiver-specific reports and preserved frequency/decoder context | Verify `rx_ext` schema/units/identity, bounded read access/terms/budget, and overlap mapping before enabling |
| wspr.live WSPRdaemon mirror | A possible future substitute only if field/precision/freshness equivalence is demonstrated | No automatic mirror failover; current schema difference prevents an equivalence assumption |
| Independent reference-beacon observations | Later cross-check of receiver drift and propagation-dependent residuals | Existing separately authorized beacon/reference qualification gate; no new beacon monitoring now |
| Receiver noise and space-weather series | Optional interpretation/context, never proof of transmitter completion or oscillator accuracy | Separate dataset enrollment, units/coverage, attribution, storage/load, and scope approval |

This roster requires no new sensor, SigMonD installation, direct connection to remote receivers, private station credentials, or changes to any transmitting device. Public extended spot data and separately provided qualification evidence have different authority. If the selected stations or reference evidence are unavailable, report the exact gap and proceed with core charts without claiming known-good frequency advice.

### Upstream identity, precision, overlap, and qualification

For initial `wspr.rx`, qualify the documented upstream `id` as an exact unsigned 64-bit value under provider/table namespace; do not round it through floating point. Retain distinct receiver reports and correction revisions. A repeated identical ID/content is a retry, changed content is a retained revision/conflict under an explicit policy, and absence from a later window alone is not a deletion. If uniqueness fails, stop affected checkpoint advancement and resolve a bounded key strategy rather than overwriting observations.

Before combining the selected ordinary and SigMonD source paths, establish a proven common reception key or retain ambiguity. WSPRdaemon receiver designators can distinguish multiple real reports under one report ID/callsign; never deduplicate that table by ID alone or sum overlapping source totals as independent receptions. Keep per-source counts, provenance, unresolved overlap, and independent receiver noise series. A demonstrably replicated report counts once in combined reception totals while distinct receivers remain distinct. Source health is separate from transmitter completion coverage.

Preserve exact original frequency representation, source units/resolution, raw mode code plus dated source-specific mapping, decoder/version, SNR, drift, and timestamp precision. Initial `wspr.rx` documents integer-Hz frequency and second-resolution time; additional fractional digits from another dataset do not automatically establish RF accuracy or replace original evidence. Do not interpret undocumented drift/metric/spread fields as known units or treat unavailable decoder provenance as zero. Advisory frequency use still requires its separate reference, matching-bias, and uncertainty gates.

Acceptance includes receiver aliases/replacement, mixed qualified/suspect/expired states, missing lock/reference evidence, distinct receivers sharing one reference (not independent corroborators), roster changes at frame boundaries, and source outage without fallback. It also includes retries, delayed/revised reports, UInt64 IDs above JavaScript's safe integer range, dense/capped single-slot queries, malformed/partial responses, source downtime/coverage changes, mode-code changes, Type 2 call ambiguity/Type 3 collisions, source overlap, multiple receivers, and source-incomplete windows. Commit retained rows/revisions and retrieval checkpoint atomically; incomplete traversal cannot become a successful empty interval. A completed frame without a report remains a completion; a spot without a bound local frame remains a reception observation.

## Transmission observation and association

### Pi adapter

Retain confirmed runtime completion evidence and the minimum supporting station/runtime context. Non-completed states serve only bounded assembly or conflict handling; they do not require a separate analytical archive. Capture accepted execution context where the current source exposes it; do not label a current configuration read as historical accepted context. Source inspection in slice A must establish which fields can be bound atomically and which remain unavailable.

The current WsprryPi major-1 native observation stream already supplies executor, boot, run, frame index/count, WSPR plan, per-request planned UTC start, terminal outcome and cleanup, station and frame call/grid, advertised power, nominal dial and RF center in nHz, placement, and available correction evidence. Type 2 explicitly marks the frame locator as unencoded. Use the native `read` stream for Pi transmissions and `read_pico` for enrolled Pico receipts. Both use the current major-1 producer. Maintain separate checkpoints and retain the physical transmitter identity even when one Pi publishes both streams.

The delivered native Pi producer supplies the accepted frame’s exact 50-bit payload as 13 lowercase hexadecimal digits in `payload50`. Type 2 supplies the other full callsign in `alternate_call` when two spellings encode the same bits. Type 3 supplies the unsigned 15-bit `call_hash`. Each scheduled frame has its own `planned_start_utc_ns`, including frame two of a pair, 120 seconds after frame one. Use these fields from the completed native `read` record and retain ambiguity when a spot matches multiple frames or callsigns. Join transmitter records to the dated station configuration effective at the UTC slot. Separately approved WSPRdaemon enrichment may later supplement either transmitter without changing completion counts; it is not part of initial collection.

Use an existing supported read-only observation surface if sufficient. Do not read or write the private settings database as a shortcut. If access or correlation requires a new supported interface, record that as an explicit scope decision rather than claiming the existing-data slice can supply it.

### Pico adapter

Use Pico-owned terminal evidence for each completed WSPR frame. Preserve the collecting Pi, enrollment assignment, and delivery sequence as receipt provenance. The delivered producer carries the accepted station call and locator, payload50, advertised power, selected dial and placement, and the slot, type, and index/count of each completed WSPR frame in the single current UDP major 1. Pi expands the authenticated receipt into a typed frame on its major-1 local reader. A stored timing-only completion remains incomplete for matching. Historical USB records and management observations are optional diagnostic evidence only; the delivered completion path does not depend on them or authorize a polling adapter.

#### Required Pico WSPR frame evidence

Use the existing compact UDP major-1 completion and the typed frame the Pi reconstructs from its authenticated receipt for the evidence below. Optional collector metadata points back to the frame or joins by effective time under the [collector-side metadata rules](#collector-side-frame-metadata). This design requires no additional Pico completion fields, collector database IDs, or protocol generation.

| Required evidence | What Pico reports and how History uses it |
| --- | --- |
| Execution and outcome | Physical Pico ID, Pico boot ID, boot-scoped execution occurrence, native job ID, and confirmed successful terminal outcome after output cleanup. Preserve the device-monotonic terminal end and observed start when available. Deduplicate by physical occurrence across retries or collecting Pis. |
| Which slot and which frame | Accepted planned UTC slot start for this frame in Unix epoch nanoseconds, WSPR mode/period, individual message type (1, 2, or 3), one-based frame index, frame count, and a common plan binding for a pair (for example, its first planned UTC slot scoped to that Pico and boot). Each completed half has its own occurrence and slot. A first-half completion says nothing about the second half. |
| Exactly what was encoded | Accepted normalized station callsign and locator, the frame's advertised dBm, and its type-specific encoded identity. Type 1 carries a plain callsign and four-character locator. Type 2 carries a compound callsign and explicitly omits the locator. Preserve any alternate valid decoding of the compound encoding, or sufficient encoding information to reproduce it. Type 3 carries a 15-bit callsign hash and a six-character locator. Preserve the hash and the accepted callsign used to generate it. Keep station context and on-air fields distinct. |
| Where to look | Accepted nominal RF center for this frame after placement, with exact units and frequency convention, plus the dial frequency and signed placement actually selected when applicable. Derive the band from that RF context. Receiver-reported frequency, measured RF output power, and RF-reference accuracy require independent evidence. |

For example, if a compound station sends Type 2 followed by Type 3, the first slot carries its compound call and power. A receiver may supply a cached grid for that spot. The second slot carries the call hash, six-character grid, and power. Match each report to its own slot and message semantics. Preserve a receiver-supplied grid as receiver evidence and a decoded hash expansion as a receiver interpretation.

At ingestion, retain terminal evidence with a missing, conflicting, or incorrectly bound required field as incomplete and expose the reason. Hold it out of the identified Pico WSPR frame projection and matching until the exact context is available. Optional collector metadata cannot supply missing encoder or terminal evidence. A current settings snapshot, a station configuration revision, a nearby spot, or a matching job number from another boot cannot fill that gap.

### Cross-source identity

Use the physical executor's stable identity as the station identity. A Pi controlling a Pico is an observer/controller of that Pico execution, not a second transmitter. Link their observations only through explicit available job/execution bindings. Where no such binding exists, preserve separate unresolved observations instead of manufacturing a common transmission ID. Define source precedence and conflict handling in slice A.

### Frame-to-spot matching

The hardware-free [matcher verification](../../tests/spot_matching/verify.py) runs with `python3 -B tests/spot_matching/verify.py` from the History checkout with the candidate Pi and Pico checkouts alongside it. It compares both encoders and reads captured major-1 native and Pico frame records. It exercises separate UTC slots for paired frames, Type 2 aliases, and distinct callsigns whose Type 3 frames have identical bits. For example, AA0NT and K0KLJ both produce hash 19169 and payload `2540b8d25709a` at EM18IG and 37 dBm. The fixture uses a 5 Hz window on two bands. Receiver-specific tolerance, collection coverage, and timestamp conventions still require validation against each feed.

Retrieve spots for bounded UTC windows and bands before applying transmitter identity rules. Filtering on the configured callsign alone can discard a Type 2 alternate spelling, a Type 3 receiver expansion, or an unresolved hash. Keep receiver text, source identity, and unmatched records. Apply the feed’s dated mode mapping. A legacy mode code shared by WSPR and FST4W requires independent mode evidence. [WSPR Live mode and query conventions](https://wspr.live/)

In replay, identical copies of one physical occurrence count once. A bound late conflict invalidates that occurrence across all observer copies and triggers reassessment of its spots. Hold contradictory copies, incomplete identities, malformed calls or locators, off-slot reports, and contradictory hash evidence out of confirmed associations. Preserve all eligible candidates for a collision. Neither a cached receiver expansion nor proximity within the accepted frequency window breaks a tie.

- Select candidates by individual UTC slot, band, compatible period/mode, and type-specific identity. Compare locators at their encoded precision, recognize equivalent Type 2 spellings, and check a resolved Type 3 call against the recorded hash. An unresolved hash or collision can leave multiple candidates. Use advertised dBm where reported and nominal RF center with receiver tolerance as supporting evidence. A public spot carries no Pico occurrence ID. Record matched, ambiguous, or unmatched with the evidence used.
- Preserve parent plans and individual two-frame identities. Handle compound and hashed calls explicitly; unknown encoded identity remains unknown.
- Treat frequency as supporting evidence because receiver offsets affect reported frequency.
- Keep multiple same-callsign transmitters ambiguous when available evidence cannot distinguish them.
- Allow late spots to attach or revise an association without duplicating the spot; retain matcher provenance.
- Keep unmatched spots visible. A positive remote report can establish reception even when local execution evidence is missing; it must not fabricate a local start or completion observation.

Keep a calibration candidate set and its rejection reasons auditable independently of the final frequency-filtered associations. Prefer time, encoded identity, and independently available station context when those establish an unambiguous association. Do not use the consensus estimate being evaluated to tighten matching and then claim the selected residuals independently confirm it. Where frequency is necessary to distinguish candidates, expose that selection and withhold advice if its bias cannot be bounded. Broadening a search must not resolve same-callsign collisions by assumption.

A completed local transmission with no associated spots is labeled “No reports collected.” It is not automatically a propagation failure, a failed decode, or proof of remote receiver availability. Show partial or unavailable collection coverage alongside this label.

## Grafana views

### Reception dashboard

| Panel | Operator question | Interpretation |
| --- | --- | --- |
| Unique receivers and received UTC cycles by band | Which paths and UTC slots contain reports? | Received cycles are not a count of all attempted transmissions |
| UTC-hour by band heat map | Which operating windows repeatedly produce reports? | Show sample support and selected date range |
| Distance distribution and maximum distance | What is typical reach, and what are the outliers? | Maximum distance alone is not overall performance |
| Per-receiver SNR over time | How does a consistent path change? | Do not silently combine changing receiver populations |
| Receiver map | Where are reports coming from? | Derived locator positions have locator precision |
| Collection status | How fresh and complete are these observations? | Distinguish zero reports, pending reconciliation, and missing data |

Initial reception filters identify callsigns and dates, not necessarily uniquely identified physical transmitters. Device filters become authoritative only where a supported association exists. Query retained data by explicit time range, band, station/callsign, and receiver as appropriate.

### Transmission timeline

Provide one lane per physical transmitter containing only confirmed completed transmissions and their attributable WSPR frames. Do not render pending, failed, canceled, skipped, or unknown transmission rows. Render exact intervals only when supported; otherwise show completion points or explicitly qualified intervals. Keep source availability, disconnects, backlog, and collection gaps in a separate aligned health panel; an outage cannot extend or manufacture a transmission interval.

Selecting a completed transmission opens its minimal accepted context, individual attributable frames, completion evidence/provenance, and associated receiver reports. Show uncertain spot associations explicitly without treating uncertain completion as a transmission. Keep collection health separate, and keep calibration evidence and analysis in the advisory view.

Dashboard design and review require Impeccable. Preserve Grafana's familiar operating patterns, provide textual state labels rather than color alone, keep units and UTC semantics consistent, and make freshness and missing-data states prominent. Desktop and mobile rendering checks are acceptance work for implementation, not completed evidence in this plan.

### Static dashboard mockups

**Layout reference only:** The desktop and mobile timeline images depict outcomes and health placement outside the completed-transmission-only specification. Failed/unknown rows, selected-failure details, and mixed health/transmission entries are not approved behavior. These synthetic assets serve as layout references only. Specification-conforming mockups require completed entries, separate collection health, and separate calibration evidence.

These Grafana-style concept images use synthetic data for layout and terminology review. They are static documentation assets, not screenshots of implemented dashboards, importable Grafana JSON, working controls, or evidence of collection, transmission, or calibration. Example identifiers, counts, traces, eligibility states, and timestamps are invented. The dark palette follows familiar Grafana panel patterns; final theme choice and panel configuration remain implementation decisions.

| Mockup | Planning scope | Editable source |
| --- | --- | --- |
| [Reception overview](transmission-history-mockups/reception-overview.png) | Slice B: UTC-hour/band reception, distance distribution, receiver SNR, coverage, and collection freshness | [SVG](transmission-history-mockups/reception-overview.svg) |
| [Transmission timeline](transmission-history-mockups/transmission-timeline.png) | Slices C–D: physical-executor lanes, unknown coverage interval, selected-frame outcome, and evidence context | [SVG](transmission-history-mockups/transmission-timeline.svg) |
| [Advisory frequency analysis](transmission-history-mockups/frequency-consensus-advisory.png) | Slice E: apparent residuals, receiver support, execution baseline, and explicit withholding of configuration advice | [SVG](transmission-history-mockups/frequency-consensus-advisory.svg) |
| [Mobile timeline](transmission-history-mockups/transmission-timeline-mobile.png) | Proposed narrow-screen adaptation: one selected station, recent observations, frame details, and evidence quality | [SVG](transmission-history-mockups/transmission-timeline-mobile.svg) |

#### Reception overview concept

![Synthetic reception overview with UTC-hour heat map, distance distribution, per-receiver SNR, and receiver coverage table](transmission-history-mockups/reception-overview.png)

The receiver table illustrates a coverage summary; the planned receiver map is not depicted. The SNR traces represent illustrative aggregated bins, not raw integer-valued samples. A retrieved window containing zero reports remains distinct from unavailable collection. Final panels must expose their aggregation definitions and support counts.

#### Transmission timeline concept

![Synthetic transmission timeline with three physical executors, a disconnected interval, and a selected failed frame](transmission-history-mockups/transmission-timeline.png)

The selected failed frame illustrates a layout only; the completed-only specification requires a confirmed completion in that position. Move disconnect/coverage information into a separate collection-health panel. Preserve minimal provenance and explicitly ambiguous spot associations.

#### Advisory frequency analysis concept

![Synthetic frequency-analysis dashboard with receiver residuals and correction suggestions withheld because reference evidence and backend policy are not approved](transmission-history-mockups/frequency-consensus-advisory.png)

Ordinary receiver consensus remains diagnostic-only in this example. Binned fractional means of integer-Hz reports do not establish sub-Hz accuracy. The eligibility panel deliberately withholds a configuration suggestion despite apparent receiver agreement, and the view contains no Apply control. Fixture-state labels are illustrative and do not claim that acceptance checks have been run for an implementation.

#### Mobile timeline concept

![Synthetic mobile timeline with explicit unavailable coverage, recent frame observations, and selected-frame evidence](transmission-history-mockups/transmission-timeline-mobile.png)

At narrow widths, retain the single-station vertical layout but restrict its transmission list to confirmed completions. The depicted unknown rows do not meet the completed-only specification; collection gaps belong to a separate health section rather than transmission placeholders. Reception and advisory mobile layouts remain part of their implementation slices.

The PNG previews correspond to the editable SVGs at 1,440-pixel desktop and 390-pixel mobile widths. Visual acceptance covers legibility, layout, units, synthetic-data disclosure, gap semantics, and the advisory-only boundary. Static visual review does not validate Grafana interactions, keyboard accessibility, real queries, responsive code, or runtime behavior. Those checks remain the applicable slice acceptance criteria.

## Implementation slices and acceptance criteria

The slices are sequential review boundaries. Saving this plan authorizes none of their implementation, deployment, or hardware work. Each slice requires its own implementation authorization.

### Slice A: Data foundation and access verification

Deliver the shared analytical schema, source-to-field mapping, evidence/identity rules, observation-access inventory, representative recorded or synthetic fixtures, and a deployment proposal for the selected `WsprryPi/Wsprry-History` repository. Compare the still-open dedicated-VM and spare-Pi options without assuming either is selected. Distinguish fields available through supported interfaces from internal-only values and unavailable historical values.

Acceptance criteria:

- Every field has a source, unit, timestamp meaning, null/unknown behavior, and retention/completeness classification.
- The observation contract describes source evidence independently of Grafana panels and database projections. Its initial access and delivery design supports Wsprry History only; reuse examples grant no additional consumer access, fields, fan-out, or transmitter-control authority.
- Define dated station revisions, operator-entered and measured fields, and per-source units. Test a configuration change at a frame boundary, late delivery, a retroactive correction, and an uncovered interval. Map every required Pico field to the accepted encoder frame and terminal occurrence before freezing the contract.

- Pi and Pico identity mappings cover boot changes, hostname changes, controller/executor roles, and cloned or conflicting identities.
- Accepted settings are distinguished from current settings; ARM, observed running, completion, and RF measurement remain separate.
- Exact time/frequency representations preserve precision; monotonic timestamps cannot be joined across boots as absolute time.
- Duplicate, conflicting, corrected, filtered, malformed, and missing observations have documented handling.
- Supported access uses the delivered `read`/`read_pico` API and exact helper identity without competing for USB ownership or granting transmitter/configuration authority. Validate consumer mapping rather than redesigning the producer; identify any newly required interface changes separately for approval.
- Specify the station reader/forwarder privilege split and the observation-only access boundary without reusing backend/web-service identity. Document actual journal-read permissions, allowed fields/units, permitted origins, and any necessary application-side export change; queue sizing, credentials, and export-interface details remain explicit decisions rather than assumed existing capabilities.
- Produce a per-backend/mode frequency-provenance and observability matrix covering dial/audio offsets, actual random placement, requested tones, realization adjustments, correction composition, and execution bindings. Define how slices C–D preserve these fields independently of raw-poll expiration; explicitly classify unsupported or unavailable combinations.
- Define the initial analysis goal and proposed band/backend precision targets, distinguishing apparent-offset diagnostics, stability tracking, and reference-supported correction advice. Unapproved targets and unavailable required observations remain explicit blockers for advice, not for reception charts.
- Open decisions required by slices B and C have owners and resolutions or explicit blockers.

### Slice B: Spot collector and reception dashboard

Deliver station-scoped spot collection, transactional checkpoints, bounded backfill/reconciliation, PostgreSQL views, and the reception dashboard. This slice's intended scope requires no Pi/Pico producer changes.

Acceptance criteria:

- Initial ordinary collection uses wspr.live `wspr.rx`; selected SigMonD receiver evidence uses separately budgeted direct `rx_ext`; verify source table/schema, exact IDs, query limits, late corrections, and coverage against representative retained responses. Do not assume upstream CSV reconciliation or enable an unapproved dataset/provider as fallback. For the selected SigMonD receiver path, verify extended table and decoder semantics, roster mapping, validity periods, and reference-evidence state with representative rows; optional noise/other-dataset collection remains separately gated. Exercise fractional frequency, unknown spread conventions, multiple receivers under one callsign, cross-source duplicates, noise-only intervals, and provider outages. Measure extra storage and query load independently.

- Replaying a window or interruption recovery does not inflate spot, receiver, or cycle counts.
- Capped, failed, malformed, or interrupted responses cannot advance a checkpoint as complete; dense windows have a validated retrieval strategy.
- Delayed and corrected records follow the defined reconciliation policy, with provenance retained.
- Multiple enrolled stations share bounded upstream load; rate limits and outages trigger backoff and truthful freshness indicators.
- Dashboard totals reconcile with inspectable retained rows for selected windows; timezone and band filters are consistent across panels.
- Historical spot-only data is usable without inventing local transmission history or physical device identity.
- Measure actual retained spot-row, raw-payload, and index sizes, total database growth, write-ahead-log/temporary-space demand, and representative backup size using a documented sample volume and observation period. Reconcile measurements with row counts and observed ingestion rates, then revise the provisional estimates and capacity/retention proposal as a prerequisite for deployment storage selection; distinguish measured values from extrapolations.
- Desktop/mobile visual review covers populated, empty, stale, partial, and error states with accessible labels and units.

### Slice C: Pi/Pico transmission collection and timeline

Deliver adapters using the access boundaries approved in slice A, minimal supporting observations, confirmed completed transmission/frame records, a completed-only timeline, and separate collection health. Qualify consumption of the delivered major-1 native/Pico frame contracts against intended sources. No producer change is needed for the initial consumer path; a newly discovered gap requires a separate coordinated scope decision.

Acceptance criteria:

- Grafana transmission rows, timelines, counts, and drill-downs contain only unambiguously bound successful completions. Test Pi completion versus skip despite shared presentation states, Pico terminal identity, failures/cancellations/aborts, ARM-only/running/idle snapshots, and missing evidence; none may manufacture a completion. Preserve minimal supporting accepted context and provenance with bounded assembly/quarantine retention.
- Replay single Type 1, standalone Type 2 and Type 3, and paired Type 2/3 completions through the intended Pico producer, Pi receipt, and History ingestion. Change settings between acceptance and replay. Exercise a missing half, a duplicate, a wrong-boot context, and a missing or conflicting frame binding. Verify the exact per-frame fields, one count per qualifying occurrence, and explicit incomplete coverage. Recheck transport size, replay retention, and applicable Pi/Pico network and USB integration gates for any producer change.

- Run with all optional metadata disabled and zero wiring entries. Verify the same Pi and Pico completion counts, frame-to-spot matches, and core charts, with no optional reporter process or missing-sensor alert.
- For a fixed route without reporters, qualify the native admission-to-terminal bracket from actual major-1 fields and bounded host clock error. Exercise missing start callback time, an unbounded clock step, and a wiring change inside the bracket. Verify that a bare or delayed Pico completion keeps its antenna unknown and its spot match intact. Verify the positive Pico case only with independently retained, same-boot timing evidence or a causal bracket bound to that occurrence.
- When delivering optional enrichment, enable a fixed route alone, then a single reporting source. Verify a separate authorized PC can submit only its assigned observations, a lost HTTPS acknowledgment causes an idempotent retry, and optional traffic cannot displace frame collection. The core collection and timeline can be delivered independently.
- Exercise the current producer evidence on device time alone. Require an independently bound Pi journal session and a bounded log delay for selector-command placement. Preserve a committed Pi clock parent per frame. For Pico, distinguish a live filter snapshot, boot-active XA configuration, recent loopback measurement, and uniquely job-bound prepared correction. Test both selector states and both halves of a pair through collector wiring without Debug logging or a reporter. Keep physical reference-change time and relay contact unknown from the command alone.
- With no UTC mapping, verify same-clock antenna, RF-reference, and temperature associations on both Pi and Pico, including foreign clocks, stale samples, uncertain coverage, and a later clock qualification. For retained USB PPS, use the origin message fields, verify both frame endpoints and the dated wiring boundary, and reject wrong scope, dropped or conflicting pulses, and unsupported uncertainty. Verify PPS alone leaves RF-reference changes and temperature unknown.
- With the selected optional sources enabled, replay collector metadata before and after the corresponding Pi and Pico frames, including duplicate delivery after restart and a corrected effective time. Exercise a pin shared by two antennas, a switch between paired slots, a lock transition at an uncertain boundary, a wrong-boot clock mapping, a stale temperature sample, and a power reading taken outside transmission. Verify identical associations for either arrival order, retained ambiguity or missing evidence, and one completion count per physical frame.
- Pico ARM records cannot become execution-start evidence; terminal records and generic lifecycle events associate only when identity supports it.
- Collector restart, journal rotation, USB/network disconnect, origin reboot, disabled logging, clock loss/change, filtered events, and queue loss produce explicit coverage or unknown states.
- Multiple observers of one executor do not double-count its transmissions when explicit identity bindings exist; unresolved bindings remain visible.
- No accepted setting or exact duration is reconstructed from unrelated settings, polling alone, or receipt-time substitution.
- Retain approved available calibration evidence separately, with the frequency-chain execution binding, field-level provenance, and correction/reference epochs defined in slice A. Missing realization or selected-correction evidence prevents advice for affected records, not ordinary confirmed-completion display; it does not silently broaden producer scope.
- Collector/database backpressure cannot block transmission or mutate settings, scheduling, or recovery state.
- Exercise the station-side spool and authenticated outbound HTTPS path through durable central acknowledgment, lost replies, replay, reconnect, and receiver/database outages. Verify that source checkpoints cannot advance beyond unspooled observations, retries are deduplicated, and agreed overflow/rotation/resynchronization rules expose lost coverage.
- Measure queue growth under active, idle, multi-Pico, and enabled debug/GPS profiles, including physical storage-engine overhead. Demonstrate the provisional 72-hour central-outage target for the selected enrollment without loss, or report failure and explicitly revise the proposed budget/workload as an acceptance prerequisite; never claim guaranteed coverage from the central-history estimates alone.
- Test queue byte/age limits, 75%/90% indicators, the 1 GiB free-space condition, reserved-budget exhaustion, quarantine bounds, and crash points within ingestion, acknowledgment, reclamation, and eviction. Explicit loss records must survive the accepted recovery model; missing context blocks advice. Unsafe checkpoint advancement or a queue failure affecting transmitter/USB collection causes acceptance failure.
- Test 256-record/256-KiB batching, two-second normal flush scheduling, five-second connection and 15-second request deadlines, single-upload concurrency, bounded catch-up, and per-origin ordering/fairness. Exercise transient retry/jitter, server-directed delays, authentication/TLS faults, oversize/permanently rejected records, and recovery health/backlog states without duplicate counts or silent truncation.
- Verify fixed source/field/origin allowlists, station-bound ingestion, and reader/forwarder privilege separation. Arbitrary filters/paths, unauthorized origins, command-like responses, and invalid or revoked credentials must not grant reads outside scope, device/configuration mutations, or access to private application state; test the selected authentication/export contract once defined.
- Validate administrator-controlled enrollment, explicit origin allowlists, and opaque-token ingestion-only permissions. Tests reject cross-station origins, discovery-based enrollment, conflicting identities, unauthorized administration, invalid server certificates, and ingestion redirects; token secrets must be absent from stored observations, logs, URLs, and generated artifacts.
- Test issuance/expiry boundaries, rotation beginning around day 60, 14-day warnings, seven-day maximum overlap bounded by old-token expiry, atomic replacement/reload, and old-key retirement conditional on durable replacement delivery. Replay queued records under a new token without changing origin timestamps or duplicating history. Expired offline stations remain blocked until authorized recovery.
- Test per-key revocation, station disablement, and concurrent revocation/commit ordering, including lost acknowledgments and reconnect. Authentication or revocation failures preserve the bounded queue without bypass or transmitter effects. Retained key provenance supports marking suspect history and withholding affected advice; revocation does not silently erase prior records.
- Qualify public CA/DNS-01 issuance and automatic renewal with the selected tooling, or the explicitly selected private CA distribution and rollover process. Verify chain/hostname/validity rejection, TLS minimum enforcement, clock-invalid behavior, expiry monitoring, and recovery without insecure fallback or token disclosure; stations must hold no DNS automation credentials.
- On each supported OS/systemd baseline, verify root-only credential-source permissions, forwarder-only runtime credential access, and absence of secrets from the reader, environment, command arguments, logs, and routine backups. Verify digest-only central persistence and constant-time comparison, including that a lost token requires replacement rather than retrieval.
- Exercise administrator SSH provisioning with verified host identity, collector TLS verification as a token-submission prerequisite, temporary-secret removal, and durable first-upload confirmation. Exercise atomic credential replacement and forwarder-only restart with queued observations retained; qualify the approved rollback/restoration procedures as a deployment prerequisite, without transmitter or USB-collector service changes.
- Exercise Pico moves and return moves with distinct assignment IDs, non-overlapping ongoing collection authority, per-batch origin checks, unchanged physical-origin history, and no token transfer or implicit settings changes. Test atomic reassignment against concurrent ingestion, retries, lost acknowledgments, and station/key revocation; a drain allowance cannot bypass revocation or disablement.
- Validate the trial seven-day drain deadline independently of credential overlap and queue-age limits. Cover eligible pre-move backlog, prohibited post-close collection, expired drains, source boot changes, invalid UTC, an offline former station, and bounded import exceptions. Preserve original assignment/timestamps and report ambiguous or lost coverage without blocking unrelated history or treating rejection as retention acknowledgment.
- Source-event key adoption requires validation against actual boot/sequence/namespace semantics. Test retries across token rotation and rebatching, the same event through two authorized collecting stations, concurrent duplicate delivery, conflicting content under one identity, and incomplete identity. Preserve receipt provenance and conflicts without double-counting source events or inventing common transmission identities; reject unauthorized duplicate probes.
- Test compact deduplication retention through permitted replay windows, raw-payload expiry, closed-drain replay refusal, and bounded imports with expired deduplication evidence. A move invalidates current advice; ambiguous assignment or stale backlog cannot become fresh correction evidence.
- Qualify separate non-login helper/forwarder identities, actual group memberships, and the approved journal privilege arrangement. Verify no backend/web identity reuse, root shortcut, sudo, hardware/control authority, helper HTTPS token access, or forwarder journal/producer-endpoint access. Record any broader helper journal visibility and its containment explicitly.
- Test both observation endpoints through the actual producer/helper/forwarder path: expected peer acceptance, wrong UID refusal, client server-identity verification, missing/conflicting accounts, directory/socket ownership and permissions, parent-path or symlink substitution, and service restart/reconnect. Clients must not replace listener paths. If socket activation is chosen, test actual peer credentials and stale-listener handling for that lifecycle.
- Validate the selected systemd controls on each supported OS, including helper network denial, required filesystem-socket visibility, capability/device restrictions, inherited descriptors, and forwarder isolation. Read-only mounts alone cannot satisfy socket-access denial. Slow consumers or authorization faults expose collection health without transmitter/USB blocking, mutation, insecure fallback, or weakened transmitter isolation.
- Validate the observation interface using the actual selected producer/helper/forwarder paths. Refuse or exclude unauthorized peers, extra or mutation operations, arbitrary filters/paths, unknown schemas, malformed/oversized records, and secret-bearing fields under the approved contract. Verify that only the helper has journal-read authority and that the forwarder cannot access journals, application control/storage, or Pico ports.
- Verify native Pi and imported Pico allowlists, source identities, exact timestamps, receipt/profile provenance, and bounded original evidence. Accepted ARM records remain distinct from execution start; missing accepted context cannot be replaced by current settings. Test unavailable/disabled logging and operation without a browser or competing USB handle; do not assume UDP event selection meets history needs.
- Exercise startup and reconnect snapshot/event ordering, boot changes, runtime-feed overrun/resynchronization, journal rotation and missing cursors, malformed-record recovery, and slow consumers. Verify explicit coverage gaps, bounded resource use, and source checkpoints advancing only with durable local spooling; current snapshots and nearest available journal entries must not manufacture complete replay. Qualify the selected authorization, replay horizon/cadences, and recovery procedures as a deployment prerequisite, including applicable coordinated producer/companion integration gates.
- Qualify all trial local contract limits at the exact boundary and one byte/item/level beyond it, including UTF-8/JSON escaping, observation and complete-page overhead, snapshots, continuation size, concurrency, and deadlines. Verify length-prefix validation as an allocation prerequisite, bounded partial-frame handling, no record fragmentation/truncation, and independence from existing producer and HTTPS limits.
- Test duplicate keys, missing/extra fields, wrong types, unsupported versions, unknown operations, inconsistent source/boot/event/execution provenance, large decimal counters/timestamps, and unavailable-versus-zero values. Actual producer/helper/forwarder validation must refuse incompatible documents without downgrade, secret leakage, invented completion, or weakened companion contracts.
- Test partial and filtered-only pages, source head versus continuation, current-data exhaustion versus unavailable coverage, invalid/unauthorized positions, policy changes, and helper/producer restarts. Continuations advance only through examined entries represented by approved evidence, intentional policy exclusion, or durable rejection/loss decisions; local commit/replay cannot inflate completed counts.
- Test transient source faults, missing cursors, poison/oversized records, unvalidated response rejection, bounded sanitized quarantine, and crashes/bookkeeping exhaustion around rejection/checkpoint commits. Preserve the prior checkpoint for rejected pages; checkpoint advancement beyond rejected source records requires durable explicit loss. Health faults remain separate, missing calibration evidence blocks advice without hiding supported completion, and unaffected sources continue safely.
- Qualify the trial 24-hour initial journal lookback and trial ten-minute missing-cursor overlap, subject to assignment, retention, queue-age/capacity, and bounded-import rules. Test exact checkpoint resume, unavailable history, concurrent live capture and backfill, prompt available terminal-history reads, and deduplicated overlap without avoidable live-event starvation.
- Exercise consistent snapshot/watermark handoff or the approved explicitly uncertain bracketing alternative, completion concurrent with startup/reconnect, partial event pages versus stream head, producer boot changes, and overrun. No idle/ARM/planned-time evidence or unrelated snapshot settings may manufacture completion, context, or exact duration.
- Inject crashes at both sides of local observation/checkpoint commits and central delivery acknowledgment. Verify forwarder-only persistent source-checkpoint ownership, independent source/boot positions and delivery IDs, policy-revision tracking, bounded explicit policy reprocessing, and replay without inflated completed counts.
- Test exact journal cursor verification, nearest-entry mismatch, rotation/vacuum, clock changes, malformed records, quarantine/discard recovery, and bookkeeping exhaustion. New checkpoints require durable observations or explicit durable loss decisions; unrecoverable intervals remain in separate collection health, affected calibration advice is withheld, and unrelated sources may continue without transmitter or USB-collector effects.
- Completed-transmission drill-down exposes minimal supporting context and provenance and remains usable for multiple stations on desktop and mobile. Collection-health panels remain separate on both layouts; no unknown transmission placeholders or incomplete-attempt rows appear. Missing calibration evidence blocks advice without hiding confirmed completion.
- Extend slice B's storage measurements to actual transmission histories, state-change/checkpoint records, and repetitive status polls under active and idle profiles. Validate the proposed retention behavior without removing context required by retained history or advisory evidence.

### Slice D: Combined transmission/reception view

Deliver frame-to-spot matching, ambiguity handling, late association, and transmission detail panels linking local observations to reports.

Acceptance criteria:

- Tests cover ordinary and two-frame WSPR, compound/hashed identity, changed settings, same-callsign concurrent transmitters, receiver frequency offsets, unmatched spots, and unavailable local history.
- Match a verified Pico frame to multiple distinct receivers and both halves of a pair to their respective UTC slots. Include a Type 2 alias, a Type 3 hash collision, a frequency-offset receiver, and two indistinguishable same-call transmitters. Verify ambiguous rows and completed frames with no associated spot retain the correct counts.

- Late spots and revised matcher decisions update associations without duplicate reports or fabricated local execution evidence.
- Association decisions are inspectable and versioned; ambiguous candidates are never silently assigned to one device.
- Inject offsets both inside and outside proposed frequency-matching tolerances, including same-callsign collisions. The calibration candidate path must retain an unambiguously attributable offset or refuse advice with an inspectable ambiguity/selection reason; it must not silently discard displaced reports and publish a near-zero result. Record candidate counts, exclusions, and residual-dependent selection for slice E.
- “No reports collected” applies only to an eligible completed transmission and remains distinct from collection failure or pending reconciliation. Locally failed attempts do not appear as completed records.
- Completed-transmission counts and drill-down rows agree across transmission-linked reception and timeline views for the same filters. Spot-only reception totals remain separately defined and cannot create completed transmission rows or an attempted-transmission denominator.

### Slice E: Advisory frequency-consensus calibration

With slices A–D acceptance satisfied, deliver observational estimates of apparent transmitter frequency error and stability, with supporting receiver reports and explicitly qualified uncertainty. Configuration suggestions are a separately gated output within this slice, not an automatic consequence of receiver consensus. This slice is advisory only: the collector and Grafana do not apply corrections, write configuration, change calibration providers, or schedule validation transmissions. Any operator-applied correction remains a separate action through the existing approved workflow.

For each matched frame, compare reported frequency with the intended frequency expressed using the validated decoder reporting convention. The residual combines transmitter error, receiver error, propagation Doppler, and decoder/reporting effects. Agreement between receivers supports an apparent-offset estimate; agreement alone does not establish absolute accuracy. Precisely referenced receivers can still observe propagation-induced shifts; see the [Doppler measurement explanation](https://hamsci.org/doppler-instructions).

Selected calibration goals and initial eligibility defaults:

The initial goal is persistent frequency-offset and stability diagnosis, followed by reference-supported manual correction advice where qualified evidence permits it. Identify repeatable offsets, distinguish receiver/path changes where possible, and withhold a setting suggestion unless its predicted improvement exceeds the approved uncertainty. Ordinary receiver consensus remains diagnostic-only.

Start advisory qualification with ordinary single-frame WSPR on 20 m, followed by a 40 m cross-check. Evaluate whether a persistent offset can be reduced to approximately 1 Hz on the tested band. The 1 Hz value is a provisional engineering target, not an established accuracy specification, qualified acceptance threshold, or promise of achievable performance. Validate feasibility against integer-Hz spot resolution, backend realization, reference evidence, and the full uncertainty budget as a prerequisite for numerical-target approval. Other bands may retain reception and attributable diagnostic views but are outside initial correction-advice qualification.

| Configuration | Diagnostic eligibility | Initial correction-advice default |
| --- | --- | --- |
| Pi Si5351, crystal reference, fixed manual correction | Attributable frames with comparable frequency conventions | First-group validation candidate |
| Pico direct GPIO, fixed manual correction, automatic RF calibration disabled | Attributable frames with comparable frequency conventions | First-group validation candidate |
| Pico Si5351, crystal reference, fixed manual correction, automatic calibration disabled | Attributable frames with comparable frequency conventions | First-group validation candidate |
| Pi legacy GPIO, fixed manual correction | Attributable frames with comparable frequency conventions | Second group; first validate processor-specific correction composition and provenance |
| Pi RP1 GPCLK, fixed manual correction | Attributable frames with comparable frequency conventions | Second group; first validate clock model, realization, and correction semantics |
| Pi GPIO using system-clock estimates or direct PPS calibration | Diagnostics separated by correction/reference epoch | Diagnostic-only initially |
| Pico GPIO or Si5351 using automatic GPS-derived calibration | Diagnostics separated by correction/reference epoch | Diagnostic-only initially |
| Si5351 driven by an external frequency reference | Diagnostics where attribution and conventions support them | Diagnostic-only initially; scope expansion requires established reference ownership and correction authority |
| Experimental backends, unsupported profiles, or incomplete frequency provenance | Only the observations justified by available evidence | No configuration suggestions |

Candidate means selected for validation, not qualified or already supported for advice. Eligibility is determined by the physical executor and its actual correction/reference path, not by whether a Pi or Pico controller submitted the job. A configuration may receive a setting suggestion only if it passes provenance, reference, uncertainty, matching-bias, and backend-specific gates.

For first-group candidates, require a stationary, uniquely attributable transmitter, a conventional callsign in an ordinary single-frame WSPR message, and a fixed backend/reference configuration and manual correction throughout the evidence window. Retain exact accepted frequency context, including actual random placement and available synthesis adjustments, and validate the receiver/reporting convention. Random placement is eligible only when its selected value is known; incomplete context blocks advice. Two-frame plans and other identities remain supported by the broader history/matching design but are outside initial correction-advice qualification.

Advice targets the applicable existing operator-facing manual correction, not intrinsic chipset compensation or a replacement GPS-derived estimate. A single-band result cannot qualify a global PPM setting across all bands. Broader-applicability recommendations require consistency evaluation through the 40 m cross-check; if evidence is inconsistent, withhold broader advice. Even a successful two-band check does not qualify untested bands or conditions. Exact setting names, formulas, and validation procedures remain open until the backend mapping is verified.

Prerequisites:

- Reliable frame associations from slice D, including explicit handling of concurrent same-callsign transmitters, two-frame plans, and ambiguous reports.
- Exact intended frequency and the correction actually selected for the accepted execution, bound to the physical transmitter, backend, job/frame, and observation period. Current settings alone are insufficient.
- Validated mappings between transmitter frequency conventions and each supported decoder/reporting convention, including the four WSPR tones, nominal center, tone-zero references, units, and upstream rounding or quantization. Do not interpret an unexplained reference-point difference as oscillator error.
- Retained receiver identity, locator, observation time, and available software/provenance, with an explicit policy for receiver changes or multiple receivers sharing one callsign. A callsign alone does not prove an independent or stable frequency reference.
- Defined minimum support, age limits, observation windows, outlier rules, cohort rules, and uncertainty method. These values require evidence and review rather than arbitrary constants presented as qualified limits.
- Independently documented frequency-reference evidence as a prerequisite for verified receiver status. GPS position, UTC synchronization, a callsign label, or a claimed GPSDO is insufficient to establish the receiver's active frequency accuracy by itself.
- A validated backend-specific correction convention as a prerequisite for displaying a suggested configuration value. Apparent measured error and the correction to enter must remain separate fields; no sign is assumed across Pi/Pico backends.

Output eligibility:

| Output class | Eligibility and permitted claim |
| --- | --- |
| Apparent-offset/stability diagnostics | Comparable frequency conventions and attributable observations; ordinary receivers may support descriptive apparent offsets and stable-cohort trends, with receiver/path bias unresolved. No suggested configuration value follows from this class alone |
| Reference-supported correction suggestion | All frequency-provenance, matching-bias, support, freshness, reference-evidence, and uncertainty gates pass for an explicitly approved backend/mode. A verified receiver or reference-beacon method needs an approved uncertainty basis; a reference label alone does not qualify advice |

The selected defaults above define qualification scope, not completed qualification. Until the detailed backend/mode matrix, numerical error targets, reference method, and uncertainty budget are validated and approved for use, correction suggestions remain unavailable. Automatically calibrated and externally referenced configurations are diagnostic-only initially; any expanded residual-trim eligibility requires a separate scope decision. Ordinary-receiver consensus is not sufficient to recommend a configuration change, regardless of receiver count or apparent agreement.

Correction advice must distinguish observed residual error, a proposed setting delta, and the resulting replacement setting value. Name the exact backend setting and units, retain its execution baseline/revision and all composed correction components, and validate composition without double-applying an existing correction. A suggestion targets only that recorded baseline; it is not a portable global PPM recommendation. The exact permitted target settings and composition methods remain unresolved until the backend matrix is reviewed.

Invalidate current advice on a relevant settings/correction-generation change, automatic calibration update, backend/profile/reference change, conflicting provenance, expired reference evidence, lost supporting evidence, or age limit. A reboot invalidates advice unless a separately validated identity/baseline continuity rule proves applicability; no such exception is assumed initially. Retain invalidated results as historical evidence with a reason, never as current advice. An automatically changing correction must not be mistaken for a stable manual baseline.

Reference choices and trial minimum evidence:

The following values are selected planning defaults for qualification experiments, not established accuracy guarantees, production-qualified thresholds, or a substitute for a validated uncertainty method. They do not enable advice by themselves. Keep the approximately 1 Hz outcome target provisional, and withhold configuration suggestions until reference verification, source conventions, backend semantics, matching-bias checks, and the uncertainty decision rule are approved and validated.

| Reference choice | Initial use |
| --- | --- |
| Ordinary public receivers | Apparent-offset and stability diagnostics; no configuration suggestions |
| Two independently referenced receiver systems | Preferred basis for initial reference-supported advice, subject to documented active frequency accuracy and a complete path/reporting uncertainty budget |
| Trusted WSPR reference beacons heard by the same receivers | Defer receiver-bias subtraction initially; inclusion requires separate beacon enrollment, provenance, query/storage budget, and treatment of different propagation paths |
| An independently referenced local receiver or frequency measurement | Useful independent validation when available and separately authorized; not a mandatory new sensor or hardware operation in the initial collector scope |

A verified receiver needs retained evidence of its actual frequency-reference connection, active receiver configuration and reporting convention, reference accuracy, and lock or valid holdover covering the included observation window. GPS location and UTC synchronization alone do not qualify it. Two callsigns sharing receiver hardware or an oscillator do not count as two independently referenced systems. Independent reference systems also do not prove independent propagation errors. The actual receiver identities, reference devices, verification procedures, provenance format, and acceptable holdover rules remain open; this plan does not designate any existing station as verified.

| Evidence gate | Trial default |
| --- | --- |
| Verified references | Two independently referenced receiver systems with evidence covering the included frames |
| Additional corroboration | At least one additional receiver as a diagnostic cross-check; define its required overlap as part of qualification rather than treating any unrelated report as corroboration |
| Common observations | At least 12 distinct transmitted frames heard by both verified receivers, with one retained report per receiver/frame for support counting |
| Observation span | At least two hours within one unchanged transmitter/backend/reference/manual-correction epoch |
| Temporal stability | Compare two chronological blocks containing at least six common frames each; blocks are a stability check, not a claim of statistical independence |
| Receiver agreement | Verified receivers' window estimates agree within 1 Hz and are consistent with their documented uncertainty budgets |
| Attribution and selection | Unambiguous frame identity, accepted-frequency provenance, and passed offset-injection and matching-sensitivity checks |
| Reference state | Reference evidence covers included frames; unsupported lock/holdover intervals are excluded |
| Freshness at generation | The latest included transmitted frame is no older than 30 minutes, measured from frame time rather than collection receipt |
| Advice lifetime | At most one hour from generation, with immediate invalidation on any baseline, reference-validity, supporting-evidence, or relevant configuration change |

Twelve common frames at a ten-minute cadence can require more than two hours when reports are missing. Longer evidence windows are acceptable only within a stable, relevant baseline. Define a maximum window age/span as part of qualification; the minimum two-hour span and fresh last frame do not justify including arbitrarily old observations. Do not average genuine transmitter drift away to satisfy receiver agreement.

The additional receiver does not gain reference status through corroboration and cannot dominate the verified-reference estimate by supplying more reports. Disagreement must be visible and investigated. An unexplained conflict is not silently discarded, but an unverified receiver's bias does not automatically veto otherwise qualified reference evidence. Suggestions require a defined conflict-resolution and withholding rule.

Let U denote a conservative uncertainty allowance in Hz for the reference-supported residual, including reference error, propagation, reporting quantization, backend realization, and observed variability. The uncertainty construction, coverage interpretation, dependence treatment, and systematic-error bounds remain unresolved. U is not merely receiver spread, a standard error calculated from report count, or an assumed confidence interval.

The trial 20 m advice gate requires U ≤ 1 Hz, an apparent offset magnitude of at least 2 Hz, and that magnitude strictly greater than 2U. Evaluate the rounded, permitted setting change through the validated backend model and withhold it if its predicted improvement does not survive the uncertainty allowance. The precise improvement decision rule and any correction-size limit remain open pending qualification. Passing these coarse-offset gates does not establish that the correction provides 1 Hz transmitter accuracy; that remains a provisional outcome to evaluate independently.

An operator-applied correction requires an independent observation window meeting the same evidence gates. Never reuse the training window as validation evidence. Broader-applicability recommendations require the 40 m cross-check, comparing inferred PPM behavior and uncertainty rather than requiring identical Hz offsets. Withhold fixed-correction advice when drift or incompatible block estimates prevent a stable result, with a reason such as “Frequency changing—fixed correction withheld.” No trial policy authorizes scheduling or transmitting the required observations.

Proposed analysis and views:

- Compute per-report residuals in Hz and PPM using the validated frequency reference and appropriate nominal RF frequency.
- Pooling requires a defined estimand: same-frame receiver consensus and across-frame stability trends are separate products. Compare stable cohorts and stable correction/reference epochs; missing simultaneous coverage must not masquerade as within-frame agreement. Distinguish error against the intended target from known synthesis realization error rather than silently removing one.
- Summarize repeated observations per receiver and use a robust receiver-balanced consensus so one prolific receiver cannot dominate. Show support and excluded observations, not just the central estimate.
- Track stable receiver cohorts and display cohort changes. Separate within-cohort trends from shifts caused by a changing reporting population; report geographic diversity without assuming paths are statistically independent.
- Compare repeated observations across bands and correction epochs. Approximately consistent PPM error across frequencies may support an oscillator scale-error hypothesis; synthesis behavior, fixed offsets, receiver bias, and propagation remain alternative contributors.
- Keep ordinary-receiver consensus separate from a verified-reference-receiver estimate. Optionally evaluate receiver-bias estimates using trusted reference beacons heard by the same receivers near the same time and frequency; preserve the reference's uncertainty and the difference between propagation paths.
- Plot consensus apparent error in Hz/PPM, per-receiver residuals and spread, applied correction epochs, cohort changes, and collection gaps. Explicitly present insufficient, stale, ambiguous, or conflicting evidence.
- Show any suggested correction with its backend, evidence window, reference quality, estimator version, uncertainty assumptions, and expiry. Subsequent independently collected observations evaluate an operator-applied change; the sample used to derive a correction is not its validation sample.
- If trusted reference beacons are used, explicitly enroll their callsigns, observation periods, and required bands; budget the additional queries, storage, and evidence retention. Station-only collection does not implicitly authorize or supply that reference dataset.

Acceptance criteria:

- Deterministic fixtures demonstrate correct units, tone/reference mapping, PPM conversion, quantization handling, and backend-specific correction sign without mutating application state.
- Tests cover known injected transmitter offsets, receiver biases, one high-volume receiver, outliers, changing cohorts, correlated path shifts, band-dependent behavior, stale data, ambiguous frame associations, and missing reference evidence.
- Ambiguous or convention-incompatible reports are excluded from correction advice with inspectable reasons. Unsupported backends or unavailable accepted correction context produce no suggested configuration value.
- Minimum-support and freshness requirements gate advice; a small numerical spread is never presented as a justified absolute-accuracy bound when shared receiver bias or propagation uncertainty is unresolved.
- Repeated reports do not create false statistical independence. Display receiver count, frame count, cohort, empirical spread, and systematic/reference uncertainty separately; any confidence interval states its assumptions.
- Ordinary-receiver consensus is labeled apparent frequency error. Stronger absolute-calibration language requires documented reference evidence and an uncertainty budget that includes path and reporting effects.
- Ordinary reports alone never produce a suggested configuration value. Eligibility tests refuse advice for unapproved backend/mode combinations, unresolved absolute-reference uncertainty, automatic calibration under the initial diagnostic-only policy, and incomplete frequency provenance.
- Eligibility tests enforce the selected first/second-group boundaries, ordinary single-frame/conventional-callsign scope, stationary uniquely attributable execution, and stable manual-correction/reference epochs. External-reference and automatic-calibration configurations remain diagnostic-only initially. Unsupported bands or identities cannot acquire suggestion eligibility merely because general history/matching supports them.
- Evaluate the provisional approximately 1 Hz target on 20 m against source resolution and the complete uncertainty budget, then document the 40 m cross-check and limits of any broader applicability. Report infeasibility or inconclusive evidence explicitly; do not convert the provisional target into an accuracy claim or silently weaken it to pass qualification.
- Validate the trial reference/support, two-hour/common-frame, block-stability, agreement, freshness, uncertainty, and expiry gates with deterministic boundary and refusal cases. Below-threshold, stale, duplicate, non-overlapping, shared-reference, unsupported-holdover, and changing-baseline observations cannot qualify advice. Trial values require evidence-supported approval for use; the remaining reference identities, verification procedures, uncertainty method, overlap/window limits, and improvement rule remain explicit blockers.
- Suggestion eligibility requires demonstrating that the rounded permitted change's predicted improvement exceeds the approved uncertainty decision rule. Test the distinct ≥2 Hz, U ≤1 Hz, and strict >2U trial boundaries without equating successful gating with the provisional 1 Hz accuracy outcome. Test post-change evaluation on separate observations and 40 m consistency in PPM with uncertainty.
- Frequency-matching tests from slice D demonstrate offset recovery or explicit refusal, including displaced reports outside the normal association window. Evaluate sensitivity to matching/outlier thresholds and report rejected support; no selection rule may manufacture a near-zero consensus by excluding the signal error under investigation.
- Validate same-frame estimates and across-frame trends separately with changing and partially overlapping receiver cohorts. Numerical precision/accuracy targets are defined per approved band/backend and tested against source quantization and the full uncertainty budget, not only estimator spread.
- Advice identifies the exact baseline, target setting, delta, and resulting value. Tests verify correction composition and invalidation in response to manual/automatic updates, backend/reference changes, reboot, expired evidence, and changed source data or matcher decisions; stale results remain historical and cannot appear current.
- Retention tests preserve a bounded evidence package for published advice, including raw spot observations, execution frequency/correction context, cohort, reference provenance, matcher/estimator versions, and assumptions. If evidence is deliberately expired, reproducibility is marked unavailable and the result cannot remain actionable.
- Trusted-beacon comparisons, if included, validate reference identity, intended frequency, active correction/reference provenance, observation age, and receiver association. They do not claim that different propagation paths cancel exactly.
- An operator-applied correction starts a new comparison epoch. Independent subsequent observations report the resulting residual without claiming physical RF qualification solely from analytical fixtures.
- Desktop/mobile review makes advisory status, uncertainty, stale/insufficient evidence, and the absence of automatic application clear. There is no Apply action, configuration-write path, or automatic feedback loop in this slice.

Limitations:

- Common receiver bias or correlated ionospheric motion can move many reports together; adding receivers does not necessarily remove that error.
- Upstream frequency resolution and decoder conventions can limit useful precision. Averaging quantized reports does not automatically justify sub-resolution accuracy.
- The selected public `wspr.rx` schema reports integer-Hz frequency. A 1 Hz reporting step corresponds to approximately 0.071 PPM at 14 MHz and 2.1 PPM at 475 kHz; these are resolution examples, not accuracy bounds or estimator thresholds. Validate actual source semantics and achievable precision as a qualification prerequisite for each band/backend; do not assume finer-resolution evidence is available from this dataset.
- Ordinary public spots establish neither receiver-reference quality nor active hardware state. External reference evidence needs provenance and freshness.
- Frequency proximity used in spot matching can bias the residual distribution by excluding genuinely offset signals. Correction estimation requires review of matching tolerances and selection effects.
- Consensus is conditional on successful reported decodes and the available receiver cohort. It cannot characterize undetected transmissions or guarantee performance outside the sampled bands, times, backends, or conditions.
- This analysis does not calibrate RF power, replace independent conducted measurements or GPS-referenced checks, or authorize changing an existing calibration policy. Automatic correction requires a separately reviewed control design and is outside this plan.

## Validation and documentation

Use deterministic recorded or synthetic fixtures and hardware-free production-path tests appropriate to each slice. Test storage transactions, crash/restart checkpoints, replay, query truncation, malformed inputs, duplicate delivery, source conflicts, timestamp precision, and bounded resource use. Review final diffs and run whitespace checks.

If implementation changes shared Pi/Pico capabilities, schemas, descriptors, limits, or protocol-facing interfaces, follow both repositories' coordinated completion gate, including the actual network and USB integration suites against the intended source pair. External analytical schema changes alone do not establish a need to mutate firmware contracts. Any required producer change must be visible in scope and separately reviewed.

Automated collector and integration checks establish only software behavior. Live services, installation, physical USB, timing, GPIO, and RF qualification require their own applicable authorization and evidence. Do not run installation or hardware actions as incidental collector validation.

Implementation documentation must cover enrollment, read-only access, retention, analytical database backup/restore, outage recovery, backfill, observation limitations, matching semantics, and chart interpretation. Operator documentation changes in WsprryPi-Docs and Pico remain separate repository boundaries requiring authorization. No operator behavior changes solely because this plan is saved.

## Decisions still needed

| Decision | Proposed direction | Required gate |
| --- | --- | --- |
| Repository creation and setup | Public repository exists; existing on-demand collector work is separate from deployment. Licensing remains unresolved | Resolve licensing before distribution/deployment; no new implementation authorized by this plan edit |
| Additional consumers | Product-neutral evidence semantics are selected; each additional consumer requires separate scope/access authorization and a defined delivery contract. Consumer identity, field/origin access, local versus central access, replay, resource isolation, and retention remain open | Separate consumer proposal; not required for initial Wsprry History delivery |
| Deployment host | Open: dedicated Linux VM or spare Raspberry Pi; choose the exact host, OS, CPU allocation, and SSD subject to validation of the provisional 2-vCPU/comparable-Pi, 4-GB-RAM, 100-GB-SSD target | Deployment proposal in slice A; select as a deployment prerequisite |
| Observation-export interface | Delivered major-1 `read`/`read_pico` and exact producer schemas/identity/lifecycle; optional journals and future helper/forwarder remain separate | Slice A consumer mapping; slice C checkpoint/transport qualification; new producer scope requires approval |
| Bounded observation contract | Delivered closed major-1 producer schema and descriptor limits are fixed; consumer envelopes/transactions remain to qualify | Strict fixture/negative validation in slices A–C; no invented observation major |
| Observation replay and recovery | Native volatile replay, durable Pico incarnation/cursor, optional journals, and central delivery have separate checkpoints; journal lookback does not replace producer positions | Slices A/C durable transactions, conflict/loss handling, restart and reset qualification |
| Queue-default qualification | Provisional 512 MiB total/448 MiB observation budget, 64 MiB reserve, seven-day age limit, five-minute checkpoints, and 72-hour outage target; validate actual enrolled workload and revise explicitly if needed | Slice A sizing design; slice C acceptance |
| Queue engineering | Select spool format/location, physical accounting/reserve subdivision, per-record/memory/quarantine bounds, fsync/group commits, coalescing/context dependencies, and crash-safe checkpoint/eviction transactions | Slice C delivery implementation gate |
| Batch and recovery contract | Validate provisional flush/batch/time/rate/backoff values; define acknowledgment/deduplication shape, compression, fair catch-up/health scheduling, rejection/oversize recovery, and server-delay handling | Slice C delivery implementation gate |
| Authentication-default qualification | Opaque 256-bit per-station tokens, administrator-controlled enrollment, explicit origin allowlists, 90-day expiry, rotation around day 60, 14-day warning, and at most seven-day overlap selected; validate lifecycle and revocation/commit ordering | Slice C authentication acceptance |
| Certificate trust | Default public CA with automated DNS-01 renewal; private CA requires an explicit deployment choice. Select DNS name/reachability, provider, renewal tooling, expiry monitoring, trust-anchor rollover, and clock/trust recovery; no insecure fallback | Station HTTPS deployment gate |
| Credential storage and provisioning | Defaults selected: root-protected file through systemd `LoadCredential=`, central SHA-256 token digests, manual trusted SSH provisioning, and forwarder-only restart. Select supported OS/systemd baseline, paths/tooling, backup/secret-removal details, and rollback, restoration, and lost-token recovery procedures | Slice C credential implementation gate |
| Enrollment and Pico reassignment | Defaults selected: administrator-approved assignments, non-overlapping ongoing collection authority, and a trial seven-day historical drain without token transfer or implicit settings changes. Define stable-identity verification, boundary/manifest representation, bounded-import approval/quarantine, and concurrent reassignment/ingestion ordering | Slice A design; slice C reassignment implementation gate |
| Pico deduplication and replay | Physical `(pico, boot, occurrence)` plus separate receipt and delivery scope; Gap reconciliation and incomplete dispositions follow delivered handoff | Slice C canonical fixture/restart/conflict acceptance; retention horizon must cover allowed replay |
| Credential incident handling | Define suspect-key interval marking and review, advice invalidation, and administrative audit retention without silently deleting history | Operational credential-use gate |
| Enrolled devices and callsigns | Explicit stable device identities, callsigns, association periods, and bands | Slice B |
| Local observation authorization | Delivered root-owned producer path and exact helper UID/group checks; helper-to-forwarder endpoint, optional journal privilege containment, and deployment remain consumer work | Slice A access design; slice C OS credential/isolation qualification |
| Supported Pi observation access | Existing `--history-observation` producer under documented Linux transmitter-role prerequisites; no control/private-state access | Slice A verify intended producer refs and enrollments; slice C consumer integration |
| Pico completion delivery | Completed producer: authenticated UDP/ACK to enrolled Pi, 128-entry volatile trial retry ring, durable receipts, and local `read_pico`; no direct polling/USB completion adapter | Consumer slice C; extended bench/deployment gates remain separate; no consume-ACK or implicit compaction |
| Logging policy | Confirm whether existing logging is enabled and sufficient; no automatic policy change | Slice C deployment |
| Storage and retention | Separate PostgreSQL; evaluate proposed 7–30-day raw-poll retention, one-year spots/history, and long-term summaries against measured growth; define evidence pinning and deletion dependencies | Slices B–C |
| Backup and storage budget | Select database owner, backup destination/retention, disk limits, maintenance headroom, and recovery procedure using measured storage and explicit extrapolations, independently of transmitter recovery | Slice B deployment; refine in slice C |
| Upstream retrieval policy | Ordinary spots from wspr.live `wspr.rx`; selected SigMonD receivers from direct WSPRdaemon `rx_ext`, with independent bounded budgets/checkpoints and explicit source roles; no assumed CSV recovery or automatic fallback | Slice B schema/terms/load/coverage and dense-window qualification |
| Upstream revisions and identity | Exact source-specific row/receiver keys, retained revisions/provenance, cross-source overlap without lost receiver reports, dated decoder/precision mappings | Slice B uniqueness/revision/overlap tests; never deduplicate WSPRdaemon by report ID alone |
| Cross-source precedence and completion | Native and Pico source-specific predicates and identities are delivered; consumer must apply exact handoff, bound conflicts, and separate health/calibration from completed counts | Slices A/C strict mapping, fixtures, and invalidation; no completion from a spot alone |
| Matching tolerances | Define UTC/frequency rules from actual frame semantics; leave ambiguous candidates unresolved | Slice D |
| Grafana access and upstream terms | Decide private/shared access, authentication, and compliance with upstream use conditions | Deployment |
| Historical import | Select available logs and bounded import windows; mark gaps and do not promise reconstruction outside available evidence | Slices B–C |
| Calibration target qualification | Goal selected: persistent-offset/stability diagnosis and reference-supported manual advice; start single-frame WSPR on 20 m with a 40 m cross-check. Approximately 1 Hz remains provisional; validate or explicitly revisit its feasibility and uncertainty basis | Slice A evidence design; slice E advice qualification gate |
| Frequency provenance and observability | Specify the complete execution-bound chain; decide reduced eligibility versus a separately approved producer interface where observations are missing | Slice A; collect in slice C |
| Frequency-report conventions | Validate intended, realized, and reported references, units, resolution, and supported decoder/backend combinations | Model in slice A; slice E validation gate |
| Calibration matching policy | Select attributable candidate rules and bias/sensitivity gates without circular frequency filtering; unresolved collisions refuse advice | Slice D; validate in slice E |
| Trial evidence qualification | Validate two verified references plus one corroborating receiver, 12 common frames over at least two hours, two ≥6-frame blocks, ≤1 Hz reference agreement, 30-minute last-frame freshness, and one-hour advice lifetime; approve or explicitly revise defaults from evidence | Slice E configuration-suggestion gate |
| Remaining evidence rules | Select maximum window span/age, corroborating overlap, stable-cohort/outlier estimator, conflict handling, uncertainty construction/coverage, systematic bounds, rounded-change improvement rule, and correction-size limit | Slice E configuration-suggestion gate |
| SigMonD receiver selection | Collect an explicit site/receiver roster; project/operator confirmation and dated frequency-reference, uncertainty, lock/holdover, and expiry evidence establish qualification separately from membership | Slice A roster/evidence availability; slice B source mapping; slice E advisory eligibility |
| Verified frequency references | Preferred reference class selected; receiver identities, reference hardware, evidence format, verification procedures, and valid-holdover requirements remain open. Ordinary consensus stays diagnostic-only | Slice A evidence design; slice E advice qualification gate |
| Reference-beacon collection | Deferred initially; any inclusion needs explicit enrollment, budget, provenance, retention, and path-error analysis | Reference-beacon collection gate |
| Correction-advice qualification | Initial groups selected in slice E; verify the exact backend/profile/settings matrix and evidence gates. Ordinary consensus, automatic calibration, and external references remain diagnostic-only initially; scope expansion requires a separate decision | Slice E configuration-suggestion gate |
| Advisory correction semantics | Select exact target settings, delta/replacement semantics, composition, baseline bindings, invalidation, expiry, and independent post-change evaluation | Slice E configuration-suggestion gate |
| Advisory evidence lifecycle | Select evidence package, pinning/retention duration, source-revision invalidation, and historical-result behavior with expired evidence | Slice E advice publication gate |
| Stronger producer history | Reconsider only if observed gaps justify a new replayable history interface | Separately approved work |

## Explicit non-goals

- New temperature, voltage/current, forward/reflected RF power, or antenna sensors.
- Antenna switching, schedule optimization, output-power control, applying calibration changes, or any other automatic transmitter action. Slice E permits observational estimates and advisory suggestions only.
- Worldwide spot mirroring, automatic upstream-provider fallback, or silently combining archives.
- New general-purpose UDP telemetry export, new firmware history storage, or expanded control interfaces without a separate scope decision.
- Additional consumer integrations, shared-credential access, or a general-purpose multi-consumer distribution service within the initial Wsprry History scope.
- Guaranteed lossless transmission history from existing bounded logs and polling.
- Reinterpreting safety/recovery journals as an analytical transmission archive or giving Grafana access to private application state.
- Deployment, service changes, live transmission, commits, pushes, or publication as part of saving this plan.
