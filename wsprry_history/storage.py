"""Transactional observation import, spot retrieval, and slot-scoped reporting."""

import hashlib
import json
from collections import Counter
from dataclasses import asdict
from http.client import HTTPException
from pathlib import Path

from psycopg.types.json import Jsonb

from . import feed
from .matching import (
    NS,
    Frame,
    agrees_with_station,
    band,
    decide,
    identifiable,
    known,
    pi_frames,
    pico_frames,
    wspr_hash,
)
from .observation import check_page, validate


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def initialize(db):
    with db.transaction():
        db.execute(Path(__file__).with_name("schema.sql").read_text())


def evidence(db, key, body, completed, frames, planned, frequency):
    projection = None
    if frames:
        (f,) = frames
        projection = asdict(f)
        projection["calls"] = sorted(f.calls)
    slot = int(planned) // (120 * NS) * 120 if planned else None
    db.execute(
        """INSERT INTO wsprry_history.frame_evidence VALUES (%s,%s,%s,%s,%s,%s,%s)
                  ON CONFLICT DO NOTHING""",
        (
            canonical(key),
            digest(body),
            Jsonb(body),
            Jsonb(projection) if projection else None,
            slot,
            band(int(frequency)) if frequency else None,
            completed,
        ),
    )


def notice(db, pi, obj):
    db.execute(
        "INSERT INTO wsprry_history.observation_notice VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
        (pi, digest(obj), Jsonb(obj)),
    )


def bind_publication(db, pi, position, key=None, receipt=""):
    db.execute(
        "INSERT INTO wsprry_history.publication_binding VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
        (pi, position, canonical(key) if key else "", receipt),
    )


def ingest(db, pi, docs):
    counts = Counter()
    with db.transaction():
        for doc in docs:
            validate(doc, "page", "pico_page")
            check_page(doc, pi)
            native = doc["kind"] == "page"
            part = doc if native else doc["pico"]
            counts[doc["kind"]] += 1
            if native and doc["coverage"]["state"] != "continuous":
                notice(db, pi, {"stream": doc["stream"], "coverage": doc["coverage"]})
            for row in part["records"]:
                if native:
                    scope = doc["next"].rsplit(".", 1)[0]
                    position = f"{scope}.{int(row['seq']):016x}"
                    t = row.get("terminal")
                    if not t:
                        bind_publication(db, pi, position)
                        if row["kind"] not in ("context",):
                            notice(db, pi, {"stream": doc["stream"], "record": row})
                        continue
                    c = t["context"]
                    if (
                        c["source"] != "native_pi"
                        or c["trust"] != "local_execution_owner"
                        or c["backend"] not in ("rpi_gpio", "rp1_gpclk", "si5351")
                    ):
                        bind_publication(db, pi, position)
                        continue
                    key = ("pi", pi, doc["stream"]["producer_boot"], c["key"]["run"], c["key"]["frame"])
                    bind_publication(db, pi, position, key)
                    if c["mode"] != "wspr":
                        evidence(db, key, {"mode": c["mode"]}, False, [], None, None)
                        continue
                    ok = (t["outcome"], t["source_outcome"], t["reason"], t["cleanup"]) == (
                        "complete",
                        "complete",
                        "confirmed",
                        "confirmed",
                    )
                    projected = pi_frames([dict(doc, records=[row])]) if ok else []
                    freq = known(c, "frequency")
                    # A contradictory terminal must withdraw earlier success even when it arrives first.
                    retained = (
                        t if ok else {k: t[k] for k in ("outcome", "source_outcome", "reason", "cleanup")}
                    )
                    evidence(
                        db,
                        key,
                        retained,
                        ok,
                        projected,
                        known(c, "planned_start_utc_ns"),
                        freq and freq["nhz"],
                    )
                else:
                    receipt = canonical(
                        [row[k] for k in ("pi", "pico", "assignment", "epoch", "boot", "sequence")]
                    )
                    if row["kind"] != "completion":
                        bind_publication(db, pi, row["position"])
                        notice(db, pi, row)
                        if row["kind"] == "completion_conflict":
                            db.execute(
                                "INSERT INTO wsprry_history.receipt_conflict VALUES (%s) ON CONFLICT DO NOTHING",
                                (receipt,),
                            )
                        continue
                    c = row["completion"]
                    key = ("pico", row["pico"], row["boot"], c["occurrence"])
                    bind_publication(db, pi, row["position"], key, receipt)
                    if c["mode"] == "wspr":
                        projected = pico_frames([dict(part, records=[row])])
                        if not projected:
                            raise ValueError("invalid WSPR completion evidence")
                        evidence(
                            db, key, c, True, projected, c["planned_start_utc_ns"], projected[0].center
                        )
                    else:
                        evidence(db, key, {"mode": c["mode"]}, False, [], None, None)
                    db.execute(
                        "INSERT INTO wsprry_history.receipt VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
                        (receipt, canonical(key), row["boot_generation"], row["position"]),
                    )
    return dict(counts)


def refresh(db, slot, channel, retrieve=feed.fetch):
    feed.validate_window(slot, channel)
    error = None
    with db.transaction():
        # Concurrent refreshes of the same slot must publish snapshots in retrieval order.
        db.execute("SELECT pg_advisory_xact_lock(%s)", (slot * 2048 + channel + 1,))
        try:
            rows = retrieve(slot, channel)
        except (OSError, HTTPException, ValueError, KeyError, TypeError, EOFError) as exc:
            error = (
                (str(exc) or type(exc).__name__)
                .replace("\0", "?")
                .encode("utf-8", "backslashreplace")
                .decode()[:1024]
            )
        if error is None:
            # A window owns one snapshot. An ID still present in another window
            # cannot silently remove a row from that window's successful fetch.
            try:
                with db.transaction():
                    db.execute("DELETE FROM wsprry_history.spot WHERE slot=%s AND band=%s", (slot, channel))
                    if rows:
                        with db.cursor() as cur:
                            cur.executemany(
                                """INSERT INTO wsprry_history.spot VALUES (%s,%s,%s,%s)
                                   ON CONFLICT (id) DO NOTHING""",
                                [(r["id"], slot, channel, Jsonb(r)) for r in rows],
                            )
                            if cur.rowcount != len(rows):
                                raise ValueError("spot ID already belongs to another fetch window")
            except ValueError as exc:
                error = str(exc)
        db.execute(
            """INSERT INTO wsprry_history.fetch_window VALUES (%s,%s,statement_timestamp(),
                    CASE WHEN %s::text IS NULL THEN statement_timestamp() END,%s) ON CONFLICT (slot,band) DO UPDATE SET
                    checked_at=excluded.checked_at,error=excluded.error,
                    last_success=coalesce(excluded.last_success,wsprry_history.fetch_window.last_success)""",
            (slot, channel, error, error),
        )
    if error is not None:
        raise ValueError(f"wspr.live fetch failed: {error}")


def report(db, slot, channel, tolerance):
    feed.validate_window(slot, channel)
    if not 0 <= tolerance <= 1000:
        raise ValueError("tolerance must be 0–1000 Hz")
    with db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        args = (slot, channel)
        health = db.execute(
            """SELECT last_success, error FROM wsprry_history.fetch_window
                               WHERE slot=%s AND band=%s""",
            args,
        ).fetchone()
        coverage = "not_fetched" if not health else "fetch_failed" if health[1] else "fetched"
        frames = {}
        eligible = []
        for key, projection, body in db.execute(
            """SELECT frame_key, projection, body FROM wsprry_history.completed
                WHERE slot=%s AND band=%s ORDER BY frame_key""",
            args,
        ):
            k = tuple(json.loads(key))
            selector = body.get("frame", body).get("selector", {"state": "unknown"})
            frames[k] = {"key": k, "selector": selector, "matched": [], "ambiguous": []}
            frames[k]["frame"] = None
            if projection:
                projection.update(key=k, calls=frozenset(projection["calls"]))
                frame = Frame(**projection)
                frames[k]["frame"] = {
                    "planned_start_utc_ns": str(frame.time),
                    "center_nhz": str(frame.center),
                    "type": frame.kind,
                    "encoded_calls": sorted(frame.calls),
                    "encoded_grid": frame.grid,
                    "call_hash": frame.hash,
                    "advertised_dbm": frame.power,
                    "payload50": frame.bits,
                }
                if identifiable(frame, wspr_hash) and agrees_with_station(frame, body):
                    eligible.append(frame)
        counts = dict.fromkeys(("matched", "ambiguous", "unmatched"), 0)
        spots = []
        for (r,) in db.execute(
            "SELECT body FROM wsprry_history.spot WHERE slot=%s AND band=%s ORDER BY id", args
        ):
            status, keys = decide(eligible, feed.normalized(r), tolerance * NS, wspr_hash)
            counts[status] += 1
            for key in keys:
                frames[key][status].append(str(r["id"]))
            spots.append(
                {
                    "id": str(r["id"]),
                    "receiver": r["rx_sign"],
                    "call": r["tx_sign"],
                    "hz": r["frequency"],
                    "snr_db": r["snr"],
                    "receiver_locator": r["rx_loc"],
                    "status": status,
                    "candidates": sorted(keys),
                }
            )
        eligible_keys = {f.key for f in eligible}
        for f in frames.values():
            if f["key"] not in eligible_keys:
                f["status"] = "incomplete_frame_evidence"
            elif f["matched"]:
                f["status"] = "matched"
            elif f["ambiguous"]:
                f["status"] = "ambiguous"
            elif coverage == "fetched":
                f["status"] = "no_collected_match"
            else:
                f["status"] = coverage
        return {
            "utc_slot_epoch": slot,
            "wspr_live_band": channel,
            "tolerance_hz": tolerance,
            "fetch": coverage,
            "last_success": health[0].isoformat() if health and health[0] else None,
            "fetch_error": health[1] if health else None,
            "completed_frames": len(frames),
            "spot_counts": counts,
            "frames": list(frames.values()),
            "spots": spots,
        }
