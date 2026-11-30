"""Transactional observation import, spot retrieval, and slot-scoped reporting."""

import hashlib
import json
from collections import Counter
from dataclasses import asdict
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError

from psycopg.types.json import Jsonb

from . import feed, reception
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
        # Serialize concurrent first installs as well as upgrades of unversioned databases.
        db.execute("SELECT pg_advisory_xact_lock(1465077842, 1)")
        db.execute("CREATE SCHEMA IF NOT EXISTS wsprry_history")
        db.execute("""CREATE TABLE IF NOT EXISTS wsprry_history.schema_version (
                   version integer PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())""")
        versions = db.execute(
            "SELECT version FROM wsprry_history.schema_version ORDER BY version"
        ).fetchall()
        if not versions:
            db.execute(Path(__file__).with_name("schema.sql").read_text())
            db.execute(Path(__file__).with_name("foundation.sql").read_text())
            db.execute("INSERT INTO wsprry_history.schema_version (version) VALUES (1)")
            versions = [(1,)]
        if versions == [(1,)]:
            db.execute(Path(__file__).with_name("reception.sql").read_text())
            db.execute("INSERT INTO wsprry_history.schema_version (version) VALUES (2)")
            versions = [(1,), (2,)]
        if versions == [(1,), (2,)]:
            db.execute(Path(__file__).with_name("transmission.sql").read_text())
            db.execute("INSERT INTO wsprry_history.schema_version (version) VALUES (3)")
        elif versions != [(1,), (2,), (3,)]:
            raise ValueError("unsupported History database version")


def evidence(db, pi, position, key, body, completed, frames, planned, frequency, receipt=""):
    projection = None
    if frames:
        (f,) = frames
        projection = asdict(f)
        projection["calls"] = sorted(f.calls)
    slot = int(planned) // (120 * NS) * 120 if planned else None
    frame_key, body_digest = canonical(key), digest(body)
    if db.execute(
        "SELECT 1 FROM wsprry_history.frame_witness WHERE frame_key=%s AND expired LIMIT 1",
        (frame_key,),
    ).fetchone():
        db.execute(
            "INSERT INTO wsprry_history.frame_witness(frame_key,digest,expired) VALUES(%s,%s,true) ON CONFLICT DO NOTHING",
            (frame_key, body_digest),
        )
        return
    db.execute(
        """INSERT INTO wsprry_history.frame_evidence VALUES (%s,%s,%s,%s,%s,%s,%s)
                  ON CONFLICT DO NOTHING""",
        (
            frame_key,
            body_digest,
            Jsonb(body),
            Jsonb(projection) if projection else None,
            slot,
            band(int(frequency)) if frequency else None,
            completed,
        ),
    )
    db.execute(
        """INSERT INTO wsprry_history.evidence_origin (pi,position,frame_key,receipt_key,digest)
           VALUES (%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
        (pi, position, frame_key, receipt, body_digest),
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
                ingest_row(db, pi, doc["stream"] if native else None, row)
    return dict(counts)


def ingest_row(db, pi, stream, row):
    """Project one validated producer publication inside the caller's transaction."""
    if stream is not None:
        scope = f"01.{stream['policy']:08x}.{stream['producer_boot']}.{stream['stream_epoch']}"
        position = f"{scope}.{int(row['seq']):016x}"
        t = row.get("terminal")
        if not t:
            bind_publication(db, pi, position)
            if row["kind"] not in ("context",):
                notice(db, pi, {"stream": stream, "record": row})
            return
        c = t["context"]
        if (
            c["source"] != "native_pi"
            or c["trust"] != "local_execution_owner"
            or c["backend"] not in ("rpi_gpio", "rp1_gpclk", "si5351")
        ):
            bind_publication(db, pi, position)
            return
        key = ("pi", pi, stream["producer_boot"], c["key"]["run"], c["key"]["frame"])
        bind_publication(db, pi, position, key)
        ok = c["lifecycle"] == "finite_frame" and (
            t["outcome"],
            t["source_outcome"],
            t["reason"],
            t["cleanup"],
        ) == (
            "complete",
            "complete",
            "confirmed",
            "confirmed",
        )
        projected = (
            pi_frames(
                [
                    {
                        "contract": "wsprrypi.history-observation",
                        "major": 1,
                        "kind": "page",
                        "stream": stream,
                        "records": [row],
                    }
                ]
            )
            if ok
            else []
        )
        freq = known(c, "frequency")
        # A contradictory terminal must withdraw earlier success even when it arrives first.
        retained = (
            t
            if ok
            else {k: t[k] for k in ("outcome", "source_outcome", "reason", "cleanup")}
        )
        evidence(
            db,
            pi,
            position,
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
            return
        c = row["completion"]
        key = ("pico", row["pico"], row["boot"], c["occurrence"])
        bind_publication(db, pi, row["position"], key, receipt)
        projected = (
            pico_frames([{"state": "ready", "records": [row]}])
            if c["mode"] == "wspr"
            else []
        )
        if c["mode"] == "wspr" and not projected:
            raise ValueError("invalid WSPR completion evidence")
        evidence(
            db,
            pi,
            row["position"],
            key,
            c,
            True,
            projected,
            c["planned_start_utc_ns"],
            projected[0].center if projected else None,
            receipt,
        )
        db.execute(
            "INSERT INTO wsprry_history.receipt VALUES (%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            (receipt, canonical(key), row["boot_generation"], row["position"]),
        )


def refresh(db, slot, channel, retrieve=feed.fetch):
    feed.validate_window(slot, channel)
    # Serialize snapshot publication before reserving the shared request ticket.
    lock = (slot * 2048 + channel + 1,)
    db.execute("SELECT pg_advisory_lock(%s)", lock)
    try:
        return refresh_locked(db, slot, channel, retrieve)
    finally:
        db.execute("SELECT pg_advisory_unlock(%s)", lock)


def refresh_locked(db, slot, channel, retrieve):
    error = None
    if retrieve is feed.fetch:
        try:
            reception.reserve(db, "live")
        except reception.Deferred as exc:
            error = str(exc)
    with db.transaction():
        try:
            if error is None:
                rows = retrieve(slot, channel)
        except (OSError, HTTPException, ValueError, KeyError, TypeError, EOFError) as exc:
            if isinstance(exc, HTTPError):
                if exc.code in (401, 403, 429) or exc.code >= 500:
                    reception.backoff(db, "live", reception.retry_delay(exc.headers.get("Retry-After")))
                exc.close()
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
                    db.execute(
                        """INSERT INTO wsprry_history.spot_revision (id,body,observed_at,digest)
                           SELECT id,body,statement_timestamp(),sha256(convert_to(body::text,'UTF8'))
                           FROM wsprry_history.spot WHERE slot=%s AND band=%s
                           ON CONFLICT DO NOTHING""",
                        (slot, channel),
                    )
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
                WHERE slot=%s AND band=%s AND coalesce(body#>>'{context,mode}', body->>'mode')='wspr'
                ORDER BY frame_key""",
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
