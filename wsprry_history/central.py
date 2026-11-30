"""Station-bound ingestion and operator-managed credential and assignment fences."""

import hashlib
import hmac
import os
import re
import secrets
from pathlib import Path

from psycopg.types.json import Jsonb

from . import handoff as wire
from . import storage

BEARER = re.compile(r"([a-f0-9]{32})\.([a-f0-9]{64})")


class Unauthorized(ValueError):
    """No origin or deduplication information may be returned."""


def secret_digest(secret):
    return hashlib.sha256(secret.encode("ascii")).digest()


def issue(db, pi, path, replace=None):
    """Persist only a digest. Create the operator's transfer file exclusively."""
    key = secrets.token_hex(16)
    value = secrets.token_hex(32)
    path = Path(path)
    with db.transaction():
        if not db.execute(
            "SELECT 1 FROM wsprry_history.station WHERE pi=%s AND enabled FOR UPDATE",
            (pi,),
        ).fetchone():
            raise ValueError("unknown or disabled station")
        active = db.execute(
            """SELECT key_id FROM wsprry_history.station_key WHERE pi=%s
                 AND retired IS NULL AND expires>now() FOR UPDATE""",
            (pi,),
        ).fetchall()
        if replace:
            wire.check(active == [(replace,)])
            db.execute(
                "UPDATE wsprry_history.station_key SET expires=least(expires,now()+interval '7 days') WHERE key_id=%s",
                (replace,),
            )
        else:
            wire.check(not active)
        db.execute(
            "INSERT INTO wsprry_history.station_key(key_id,pi,digest,replaces) VALUES(%s,%s,%s,%s)",
            (key, pi, secret_digest(value), replace),
        )
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as output:
            output.write(key + "." + value + "\n")
            output.flush()
            os.fsync(output.fileno())
    return key


def authenticate(db, pi, bearer, fence):
    fence_row = db.execute(
        "SELECT digest FROM wsprry_history.ingestion_fence WHERE singleton FOR SHARE"
    ).fetchone()
    if not fence_row or not hmac.compare_digest(fence_row[0], secret_digest(fence)):
        raise Unauthorized("closed")
    match = BEARER.fullmatch(bearer)
    if not match:
        raise Unauthorized("denied")
    key, secret = match.groups()
    station = db.execute(
        "SELECT enabled FROM wsprry_history.station WHERE pi=%s FOR UPDATE", (pi,)
    ).fetchone()
    row = db.execute(
        """SELECT digest,replaces FROM wsprry_history.station_key
       WHERE key_id=%s AND pi=%s AND retired IS NULL AND expires>clock_timestamp() FOR UPDATE""",
        (key, pi),
    ).fetchone()
    if (
        not station
        or not station[0]
        or not hmac.compare_digest(row[0] if row else bytes(32), secret_digest(secret))
        or not row
    ):
        raise Unauthorized("denied")
    return key, row[1]


def authorize_origin(db, pi, row):
    # This lock orders grant closure with the acceptance transaction. A returned
    # assignment ID can never reopen its original grant.
    grant = db.execute(
        """SELECT closed IS NULL,incarnation,last_position,drain_until>clock_timestamp()
        FROM wsprry_history.pico_grant WHERE pi=%s AND pico=%s AND assignment=%s AND epoch=%s AND NOT suspended FOR SHARE""",
        (pi, row["pico"], row["assignment"], row["epoch"]),
    ).fetchone()
    if not grant:
        return False
    active, incarnation, last, drain = grant
    scope, n = wire.position("pico", row["position"])
    return active or bool(drain and scope == "01." + incarnation and n <= last)


def validate_record(pi, r):
    wire.fields(r, "id lane kind position policy body sample")
    wire.identifier(r["id"])
    lane, kind, pos, policy, body = (
        r["lane"],
        r["kind"],
        r["position"],
        r["policy"],
        r["body"],
    )
    wire.check(
        lane in wire.LANES and type(r["sample"]) is int and 0 <= r["sample"] < 2**40
    )
    if pos is not None:
        wire.position(lane, pos)
    if policy is not None:
        wire.check(isinstance(policy, str) and wire.HASH.fullmatch(policy))
    if kind == "health":
        wire.fields(body, "state baseline coverage head watermark backlog unknown_loss")
        wire.check(type(body["unknown_loss"]) is bool)
        wire.check(
            type(body["backlog"]) is int
            and 0 <= body["backlog"] <= 2**31
            and body["state"] in ("reachable", "unavailable")
        )
        if body["state"] == "unavailable":
            wire.check(
                all(
                    body[k] is None
                    for k in ("baseline", "coverage", "head", "watermark")
                )
            )
        else:
            wire.check(
                pos is not None
                and policy is not None
                and wire.position(lane, body["head"])[0] == wire.position(lane, pos)[0]
            )
            if lane == "native":
                wire.fragment("coverage", body["coverage"])
                wire.check(body["baseline"] in wire.BASELINES[:3])
                if body["baseline"] == "ready":
                    wire.check(
                        wire.position(lane, body["watermark"])[0]
                        == wire.position(lane, pos)[0]
                    )
                else:
                    wire.check(body["watermark"] is None)
            else:
                wire.check(
                    body["baseline"] == "receipt_store"
                    and body["coverage"] is None
                    and body["watermark"] is None
                )
        return None
    wire.check(policy is not None and pos is not None)
    if kind == "event":
        return wire.check_row(pi, lane, pos, body)
    if kind == "boundary":
        wire.fields(body, "reason previous")
        wire.check(body["reason"] in ("initial", "policy_change", "expired", "reset"))
        if body["previous"] is not None:
            wire.position(lane, body["previous"])
    elif kind == "loss" and body.get("reason") == "source_window" and "first_ordinal" in body:
        wire.fields(body, "reason first_ordinal last_ordinal publications")
        first, last, count = (body[k] for k in ("first_ordinal", "last_ordinal", "publications"))
        wire.check(all(type(n) is int for n in (first, last, count))
                   and 1 <= first <= last <= wire.position(lane, pos)[1] and count == last-first+1)
    else:
        wire.check(kind in ("excluded", "loss"))
        wire.fields(body, "first reason" if kind == "loss" else "first")
        if kind == "loss":
            wire.check(body["reason"] in ("capacity", "expired", "source_window"))
        scope, first = wire.position(lane, body["first"])
        s, last = wire.position(lane, pos)
        wire.check(s == scope and first <= last)
    return None


def accept(db, batch, bearer, fence):
    wire.fields(batch, "v pi records")
    pi = wire.identifier(batch["pi"])
    records = batch["records"]
    wire.check(
        type(batch["v"]) is int
        and batch["v"] == 1
        and isinstance(records, list)
        and 0 < len(records) <= wire.MAX_ITEMS
    )
    wire.check(len(wire.encode(batch)) <= wire.BATCH_BYTES)
    results = []
    seen = set()
    with db.transaction():
        key, replaces = authenticate(db, pi, bearer, fence)
        assignments = set()
        for rec in records:
            stream = validate_record(pi, rec)
            ident = rec["id"]
            wire.check(ident not in seen)
            seen.add(ident)
            digest = wire.digest(rec)
            allowed = (
                rec["kind"] != "event"
                or rec["lane"] == "native"
                or authorize_origin(db, pi, rec["body"])
            )
            status = "withheld"
            if allowed:
                if rec["kind"] == "event" and rec["lane"] == "pico":
                    assignments.add(rec["body"]["assignment"])
                inserted = db.execute(
                    """INSERT INTO wsprry_history.delivery(pi,id,digest,key_id,kind,lane,position,policy,sample)
                  VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id""",
                    (
                        pi,
                        ident,
                        digest,
                        key,
                        rec["kind"],
                        rec["lane"],
                        rec["position"],
                        rec["policy"],
                        rec["sample"],
                    ),
                ).fetchone()
                if inserted:
                    if rec["kind"] == "event":
                        storage.ingest_row(db, pi, stream, rec["body"])
                    else:
                        db.execute(
                            "INSERT INTO wsprry_history.station_health VALUES (%s,%s,%s)",
                            (pi, ident, Jsonb(rec["body"])),
                        )
                    if rec["kind"] == "loss" and rec["body"].get("reason") == "source_window" and "first_ordinal" in rec["body"]:
                        scope, _ = wire.position(rec["lane"],rec["position"])
                        storage.notice(db,pi,dict(rec["body"],scope=scope,lane=rec["lane"]))
                    status = "accepted"
                elif db.execute(
                    "SELECT digest FROM wsprry_history.delivery WHERE pi=%s AND id=%s",
                    (pi, ident),
                ).fetchone() == (digest,):
                    status = "accepted"
                else:
                    db.execute(
                        """INSERT INTO wsprry_history.delivery_conflict(pi,id,digest,key_id)
                        VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING""",
                        (pi, ident, digest, key),
                    )
            results.append({"id": ident, "digest": digest, "status": status})
        if not db.execute(
            "SELECT expires>clock_timestamp() FROM wsprry_history.station_key WHERE key_id=%s",
            (key,),
        ).fetchone()[0]:
            raise Unauthorized("expired")
        if (
            assignments
            and db.execute(
                """SELECT EXISTS(SELECT FROM wsprry_history.pico_grant WHERE assignment=ANY(%s)
                 AND drain_until<=clock_timestamp())""",
                (list(assignments),),
            ).fetchone()[0]
        ):
            raise Unauthorized("drain expired")
        if any(r["status"] == "accepted" for r in results):
            db.execute(
                "UPDATE wsprry_history.station_key SET first_delivery=coalesce(first_delivery,now()) WHERE key_id=%s",
                (key,),
            )
            if replaces:
                db.execute(
                    "UPDATE wsprry_history.station_key SET retired=coalesce(retired,now()) WHERE key_id=%s",
                    (replaces,),
                )
    return {"v": 1, "batch": wire.digest(batch), "results": results}
