"""Reconcile one bounded WSPR-2 cycle from a consistent PostgreSQL snapshot."""

import json
from collections import Counter
from dataclasses import replace
from datetime import timezone
from decimal import Decimal
from hashlib import sha256

from psycopg.errors import DeadlockDetected, SerializationFailure
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from . import feed
from .matching import NS, Frame, agrees_with_station, assess, identifiable, wspr_hash

VERSION_NUMBER = 1
VERSION = f"wspr-2/{VERSION_NUMBER}"
DEFAULT_HZ = 5


def rows(db, query, args=()):
    with db.cursor(row_factory=dict_row) as cur:
        return cur.execute(query, args).fetchall()


def frames_in(db, slot, band):
    frames, eligible = {}, []
    for key, digest, projection, body in db.execute(
        """SELECT frame_key,digest,projection,body FROM wsprry_history.completed
        WHERE slot=%s AND band=%s AND coalesce(body#>>'{context,mode}',body->>'mode')='wspr'
        ORDER BY frame_key""",
        (slot, band),
    ):
        k = tuple(json.loads(key))
        selector = (body.get("frame") or body).get("selector", {"state": "unknown"})
        item = {
            "key": k,
            "frame_id": sha256(key.encode()).hexdigest(),
            "digest": digest,
            "selector": selector,
            "matched": [],
            "ambiguous": [],
            "frame": None,
            "eligible": False,
            "support_count": 0,
            "parent": body.get("job") if k[0] == "pico" else k[3],
        }
        frames[k] = item
        if projection:
            frame = Frame(
                **dict(projection, key=k, calls=frozenset(projection["calls"]))
            )
            item["frame"] = {
                "planned_start_utc_ns": str(frame.time),
                "center_nhz": str(frame.center),
                "type": frame.kind,
                "encoded_calls": sorted(frame.calls),
                "encoded_grid": frame.grid,
                "call_hash": frame.hash,
                "hash_input": frame.hash_input,
                "advertised_dbm": frame.power,
                "payload50": frame.bits,
            }
            item["eligible"] = identifiable(frame, wspr_hash) and agrees_with_station(
                frame, body
            )
            if item["eligible"]:
                eligible.append(frame)
    return frames, eligible


def retrieval(db, slot, band):
    health = db.execute(
        """SELECT checked_at,last_success,error FROM wsprry_history.fetch_window
                        WHERE slot=%s AND band=%s""",
        (slot, band),
    ).fetchone()
    scans = rows(
        db,
        """SELECT source,scan_id,lane,state,scope,encode(scope_digest,'hex') AS digest,
                    attempted_at,last_success,detail FROM wsprry_history.rx_scan
                    WHERE slot=%s AND band=%s AND scope=wsprry_history.rx_scope(slot,band,source)
                    ORDER BY attempted_at NULLS FIRST,scan_id""",
        (slot, band),
    )

    scans.extend(rows(db, """SELECT 'wd' AS source,NULL::bigint AS scan_id,'wd10' AS lane,state,
                jsonb_build_object('calls',jsonb_build_array(tx),'all_receivers',true) AS scope,
                tx AS digest,attempted_at,last_success,detail FROM wsprry_history.wd10_coverage
                WHERE slot=%s ORDER BY tx""",(slot,)))

    def utc(value):
        return value.astimezone(timezone.utc).isoformat() if value else None

    for scan in scans:
        for field in ("attempted_at", "last_success"):
            scan[field] = utc(scan[field])
    if health:
        health = (utc(health[0]), utc(health[1]), health[2])
        scans.append(
            {
                "source": "live",
                "lane": "slot command",
                "state": "error" if health[2] else "complete",
                "scope": None,
                "scan_id": None,
                "attempted_at": health[0],
                "last_success": health[1],
                "detail": health[2],
            }
        )
    return health, scans


def coverage_for(frame, scans, source):
    relevant = [s for s in scans if s["source"] == source]
    if source == "wd" and frame["frame"]:
        calls = set(frame["frame"]["encoded_calls"])
        relevant = [s for s in relevant if s["lane"] != "wd10" or calls.intersection(s["scope"]["calls"])]
    if not relevant:
        return "not_fetched"
    # Simultaneous lanes can have a pending refresh while older evidence remains usable.
    ordered = sorted(
        relevant,
        key=lambda s: (s["attempted_at"] or "", s["scan_id"] or 0),
        reverse=True,
    )
    pending = next(
        (
            s["state"]
            for s in ordered
            if s["state"] in ("pending", "running", "deferred")
        ),
        None,
    )
    if pending:
        return pending
    newest = ordered[0]
    if newest["state"] != "complete":
        return newest["state"]
    scope = newest["scope"]
    if scope is not None:
        fields = frame["frame"]
        # A callsign-filtered query cannot enumerate all decoder hash expansions.
        if (
            fields is None
            or fields["type"] == 3
            or not set(fields["encoded_calls"]) <= set(scope["calls"])
        ):
            return "partial identity coverage"
        if source == "wd" and not scope.get("all_receivers") and not scope["receivers"]:
            return "unavailable"
    return "complete"


def classify_overlap(spots):
    # Whole-band snapshots can add a matching spelling outside B's dated enrollment.
    # When the same reporter has an unlinked counterpart, its multiplicity is unknown.
    cohorts = {}
    for r in spots:
        if r["overlap"] == "verified replica":
            continue
        for name in [
            ("call", r["call"].upper()),
            *(("frame", c["frame_id"]) for c in r["support"]),
        ]:
            cohorts.setdefault((r["receiver"].upper(), name), []).append(r)
    for group in cohorts.values():
        if (
            any(r["overlap"] is None for r in group)
            and len({r["source"] for r in group}) > 1
        ):
            for r in group:
                r["overlap"] = "unresolved"
    for r in spots:
        if r["overlap"] is None:
            r["overlap"] = "single source"
    replicas = {}
    for report in spots:
        if report["overlap"] == "verified replica":
            replicas.setdefault(tuple(report["reception_key"]), []).append(report)
    for pair in replicas.values():
        decisions = {(r["status"], tuple(r["candidates"])) for r in pair}
        for r in pair:
            r["replica_assignment_disputed"] = len(decisions) > 1


def analyze(
    db, slot, band, tolerance=DEFAULT_HZ, sources="live", *, station_only=False
):
    feed.validate_window(slot, band)
    if sources not in ("live", "wd", "both") or not 0 <= tolerance <= 1000:
        raise ValueError("unknown source or tolerance outside 0–1000 Hz")
    selected = ("live", "wd") if sources == "both" else (sources,)
    frames, eligible = frames_in(db, slot, band)
    health, scans = retrieval(db, slot, band)
    known_gaps = rows(
        db,
        """SELECT executor,witness,first_slot,until_slot,b.evidence AS bounds_evidence
              FROM wsprry_history.match_gaps g LEFT JOIN wsprry_history.match_gap_bounds b USING(executor,witness)
              ORDER BY executor,witness""",
    )
    gaps = [
        g
        for g in known_gaps
        if g["first_slot"] is None or g["first_slot"] <= slot < g["until_slot"]
    ]
    profiles = rows(
        db,
        """SELECT source,reporter,receiver,hz::text,evidence,first_slot,until_slot
                      FROM wsprry_history.match_tolerance WHERE band=%s AND %s>=first_slot AND %s<until_slot
                      ORDER BY first_slot""",
        (band, slot, slot),
    )
    # A withdrawn frame can establish station relevance without granting a match.
    spellings = set()
    if station_only:
        for (projection,) in db.execute(
            """SELECT projection FROM wsprry_history.frame_evidence
              WHERE slot=%s AND band=%s AND projection IS NOT NULL""",
            (slot, band),
        ):
            spellings.update(projection["calls"])
            if projection["hash_input"]:
                spellings.update(
                    (projection["hash_input"], "<" + projection["hash_input"] + ">")
                )
    spots = []
    linked = {key: [] for key in frames}
    counts = Counter()
    for data in rows(
        db,
        """SELECT * FROM wsprry_history.match_input_report WHERE slot=%s AND band=%s
                        AND source=ANY(%s) ORDER BY source,id,site_key,receiver,digest""",
        (slot, band, list(selected)),
    ):
        r = data["body"]
        source = data["source"]
        spot = feed.normalized(r)
        frequency = Decimal(spot.freq) * NS
        if source == "wd":
            spot = replace(spot, code=1 if r["wd_pkt_mode"] == 2 else None)
            if r.get("frequency_mhz") is not None:
                frequency = Decimal(r["frequency_mhz"]) * 10**15
        matched_profiles = [
            p
            for p in profiles
            if (p["source"], p["reporter"], p["receiver"])
            == (source, r["rx_sign"], data["receiver"])
        ]
        width = (
            Decimal(matched_profiles[0]["hz"])
            if len(matched_profiles) == 1
            else Decimal(tolerance)
        )
        decision = assess(
            eligible,
            spot,
            width * NS,
            wspr_hash,
            frequency_nhz=frequency,
            gaps=gaps,
            disputed=data["disputed"],
        )
        if len(matched_profiles) > 1:
            decision.update(
                status="unmatched",
                reason="overlapping receiver qualifications",
                candidates=[],
                independent_key=None,
                frequency_dependent=False,
                post_filter=None,
                screen_changed_support=None,
                frequency_only_choice_refused=False,
            )
            for candidate in decision["support"]:
                candidate["within"] = None
        report_id = str(data["id"])
        identity = [source, report_id, data["site_key"], data["receiver"]]
        canonical = data["reception_key"] or [*identity, data["digest"]]
        if station_only and not (
            data["callsign"] or decision["support"] or r["tx_sign"].upper() in spellings
        ):
            continue
        report = {
            "id": report_id,
            "report_key": identity,
            "revision": data["digest"],
            "parser": data["parser"],
            **({"credit": "WsprDaemon (http://wsprdaemon.org)", "receiving_station": r["rx_sign"]}
               if data["parser"] == "wd10-v1" else {}),
            "in_slot_snapshot": data["in_snapshot"],
            "scan_id": data["scan_id"],
            "source": source,
            "receiver": r["rx_sign"],
            "device": data["receiver"],
            "call": r["tx_sign"],
            "receiver_locator": r["rx_loc"],
            "reported_grid": r["tx_loc"],
            "reported_power": r["power"],
            "code": r["code"],
            "packet_mode": r.get("wd_pkt_mode"),
            "report_epoch": r["slot"],
            "hz": r["frequency"],
            "frequency_mhz": r.get("frequency_mhz"),
            "snr_db": r["snr"],
            "overlap": data["overlap"],
            "reception_key": canonical,
            "disputed": data["disputed"],
            "tolerance_hz": str(width) if len(matched_profiles) <= 1 else None,
            "qualification": matched_profiles or "fixture screen",
            "convention": "UTC WSPR-2 cycle + 1 second",
            **decision,
        }
        spots.append(report)
        for support in decision["support"]:
            frames[support["key"]]["support_count"] += 1
            support["frame_id"] = frames[support["key"]]["frame_id"]
            linked[support["key"]].append(report)
        for key in decision["candidates"]:
            frames[key][decision["status"]].append(
                report_id if sources == "live" else identity
            )
    classify_overlap(spots)
    for item in frames.values():
        item["coverage"] = {s: coverage_for(item, scans, s) for s in selected}
        item["summary"] = {}
        for scope in (*selected, "both") if len(selected) == 2 else selected:
            included = selected if scope == "both" else (scope,)
            supported = [r for r in linked[item["key"]] if r["source"] in included]
            totals = {
                state: len(
                    {
                        tuple(r["report_key"])
                        for r in supported
                        if r["status"] == state and item["key"] in r["candidates"]
                    }
                )
                for state in ("matched", "ambiguous")
            }
            states = [item["coverage"][s] for s in included]
            if not item["eligible"]:
                state = "incomplete_frame_evidence"
            elif totals["matched"]:
                state = "matched"
            elif totals["ambiguous"]:
                state = "ambiguous"
            elif supported:
                state = "unassigned candidate reports"
            else:
                state = next(
                    (v for v in states if v != "complete"), "no_collected_match"
                )
                if state == "error":
                    state = "fetch_failed"
            unresolved = scope == "both" and any(
                r["overlap"] == "unresolved"
                or r["disputed"]
                or r.get("replica_assignment_disputed")
                for r in supported
            )
            combined = (
                None
                if unresolved
                else len(
                    {
                        tuple(r["reception_key"])
                        for r in supported
                        if r["status"] == "matched" and item["key"] in r["candidates"]
                    }
                )
            )
            item["summary"][scope] = {
                **totals,
                "status": state,
                "distinct_matched": combined,
            }
        item["status"] = item["summary"][sources]["status"]
    # Distinct source identities, including disputed revisions only once per decision category.
    seen = set()
    for r in spots:
        key = tuple(r["report_key"])
        if key not in seen:
            counts[r["status"]] += 1
            seen.add(key)
    return {
        "utc_slot_epoch": slot,
        "wspr_live_band": band,
        "tolerance_hz": tolerance,
        "matcher": VERSION,
        "sources": sources,
        "fetch": "not_fetched"
        if not health
        else "fetch_failed"
        if health[2]
        else "fetched",
        "last_success": health[1] if health else None,
        "fetch_error": health[2] if health else None,
        "completed_frames": len(frames),
        "spot_counts": {s: counts[s] for s in ("matched", "ambiguous", "unmatched")},
        "combined_reports": None
        if sources == "both"
        and any(r["overlap"] == "unresolved" or r["disputed"] for r in spots)
        else (
            len(seen)
            if sources != "both"
            else len({tuple(r["reception_key"]) for r in spots})
        ),
        "coverage": scans,
        "gaps": gaps,
        "gaps_outside_cycle": [
            g
            for g in known_gaps
            if g["first_slot"] is not None
            and not g["first_slot"] <= slot < g["until_slot"]
        ],
        "frames": list(frames.values()),
        "spots": spots,
    }


def reconcile(db, limit=32):
    """Lock before reading. Concurrent inputs enqueue a fresh pass after commit."""
    if not 1 <= limit <= 1000:
        raise ValueError("reconciliation limit must be 1–1000 windows")
    db.execute(
        "UPDATE wsprry_history.match_epoch SET matcher_version=%s,generation=generation+1 WHERE matcher_version<%s",
        (VERSION_NUMBER, VERSION_NUMBER),
    )
    processed = 0
    for _ in range(limit):
        try:
            if not reconcile_one(db):
                break
        except (SerializationFailure, DeadlockDetected):
            # Another collector committed evidence for this window. The transaction
            # rolled back with its dirty marker intact; retry with a fresh snapshot.
            continue
        processed += 1
    return processed


def reconcile_one(db):
    with db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        epoch, version = db.execute(
            "SELECT generation,matcher_version FROM wsprry_history.match_epoch"
        ).fetchone()
        if version != VERSION_NUMBER:
            raise ValueError("reconciliation requires the current matcher")
        row = db.execute(
            """SELECT slot,band,run_id FROM wsprry_history.match_window
            WHERE dirty OR generation<>%s ORDER BY queued_at,slot,band LIMIT 1 FOR UPDATE SKIP LOCKED""",
            (epoch,),
        ).fetchone()
        if not row:
            return False
        slot, band, previous = row
        result = analyze(db, slot, band, sources="both", station_only=True)
        result["invalidations"] = rows(
            db,
            """SELECT DISTINCT frame_key,reason,witness
            FROM wsprry_history.match_frame_window JOIN wsprry_history.match_invalidation USING(frame_key)
            WHERE slot=%s AND band=%s ORDER BY 1,2,3""",
            (slot, band),
        )
        run = previous
        if (
            not previous
            or not db.execute(
                "SELECT evidence=%s FROM wsprry_history.match_run WHERE run_id=%s",
                (Jsonb(result), previous),
            ).fetchone()[0]
        ):
            run = db.execute(
                """INSERT INTO wsprry_history.match_run(slot,band,matcher,evidence)
                           VALUES(%s,%s,%s,%s) RETURNING run_id""",
                (slot, band, VERSION, Jsonb(result)),
            ).fetchone()[0]
        db.execute(
            "UPDATE wsprry_history.match_window SET dirty=false,run_id=%s,generation=%s WHERE slot=%s AND band=%s",
            (run, epoch, slot, band),
        )
        return True
