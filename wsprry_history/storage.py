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
    band,
    known,
    pi_frames,
    pico_frames,
)
from .observation import check_page, native_expiry, pico_expiry, scope_change, validate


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
            versions = [(1,), (2,), (3,)]
        if versions == [(1,), (2,), (3,)]:
            db.execute(Path(__file__).with_name("association.sql").read_text())
            db.execute("INSERT INTO wsprry_history.schema_version (version) VALUES (4)")
            versions = [(1,), (2,), (3,), (4,)]
        if versions == [(1,), (2,), (3,), (4,)]:
            db.execute(Path(__file__).with_name("frequency.sql").read_text())
            db.execute("INSERT INTO wsprry_history.schema_version (version) VALUES (5)")
            versions = [(1,), (2,), (3,), (4,), (5,)]
        if versions == [(1,), (2,), (3,), (4,), (5,)]:
            db.execute(Path(__file__).with_name("frequency_trends.sql").read_text())
            db.execute("INSERT INTO wsprry_history.schema_version (version) VALUES (6)")
            versions = [(1,), (2,), (3,), (4,), (5,), (6,)]
        if versions == [(1,), (2,), (3,), (4,), (5,), (6,)]:
            db.execute(Path(__file__).with_name("publication_gaps.sql").read_text())
            db.execute("INSERT INTO wsprry_history.schema_version (version) VALUES (7)")
            versions = [(i,) for i in range(1, 8)]
        if versions == [(i,) for i in range(1, 8)]:
            db.execute(Path(__file__).with_name("wd10.sql").read_text())
            db.execute("INSERT INTO wsprry_history.schema_version (version) VALUES (8)")
        elif versions != [(i,) for i in range(1, 9)]:
            raise ValueError("unsupported Insights database version")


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
            validate(doc, "page", "pico_page", "resync")
            native_reset = doc["kind"] == "resync" and doc["reason"] in ("boot_changed","stream_changed","policy_changed")
            pico_reset = doc["kind"] == "pico_page" and doc["pico"]["state"] == "resync"
            if native_reset or pico_reset:
                part = doc if native_reset else doc["pico"]
                scope, floor, _ = scope_change(doc,pi,part["after"])
                notice(db,pi,{"reason":"reset","previous":part["after"],"scope":scope,
                              "lane":"native" if native_reset else "pico","resume":floor})
                counts["reset"] += 1
                continue
            if doc["kind"] == "resync" or (doc["kind"] == "pico_page" and doc["pico"]["state"] == "expired"):
                native = doc["kind"] == "resync"
                if native:
                    scope, previous, floor = native_expiry(doc, pi, doc["after"])
                else:
                    scope, previous, floor = pico_expiry(doc, pi, doc["pico"]["after"])
                notice(db, pi, {"reason": "source_window", "scope": scope, "lane": "native" if native else "pico",
                                "first_ordinal": previous + 1, "last_ordinal": floor,
                                "publications": floor - previous})
                counts["source_window"] += 1
                continue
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
        scope = f"01.{stream['policy']:08x}.{stream['incarnation']}.{stream['stream_epoch']}"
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
        key = ("pi", pi, row["process_boot"], c["key"]["run"], c["key"]["frame"])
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


def report(db, slot, channel, tolerance, sources="live", station_only=False):
    from .association import analyze

    with db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        return analyze(db, slot, channel, tolerance, sources, station_only=station_only)
