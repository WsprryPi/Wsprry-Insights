"""Paced acquisition of WsprDaemon per-receiver decodes into a local slot cache."""

import json
import sqlite3
import time
from collections import Counter
from contextlib import closing
from decimal import Decimal
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import build_opener

from psycopg import DataError
from psycopg.types.json import Jsonb

from . import observation, reception
from .matching import NS
from .matching import band as frequency_band

# Leave time for upload before the first search. This is an operating policy,
# not a guarantee about when a remote station has finished uploading.
DELAY = 600
ENDPOINT = "http://wd10.wsprdaemon.org/"
MAX_ROW_BYTES = 1024 * 1024
METRES = {
    2200: -1,
    630: 0,
    160: 1,
    80: 3,
    60: 5,
    40: 7,
    30: 10,
    20: 14,
    17: 18,
    15: 21,
    12: 24,
    10: 28,
    6: 50,
    4: 70,
    2: 144,
    Decimal("0.7"): 432,
    Decimal("0.23"): 1296,
}


def cutoff(now):
    return (int(now) - DELAY) // 120 * 120


def plan(db, call, first, until, *, repair=False):
    reception.token(call)
    if (
        first % 120
        or until % 120
        or not 0 <= first < until <= 4294967280
        or until - first > 7 * 86400
    ):
        raise ValueError("expected an aligned WD10 interval of at most seven days")
    if until > cutoff(time.time()):
        raise ValueError("WD10 interval has not reached the upload cutoff")
    db.execute(
        """INSERT INTO wsprry_history.wd10_slot(tx,slot)
        SELECT %s,s FROM generate_series(%s::bigint,%s::bigint-120,120) s
        WHERE EXISTS (SELECT FROM wsprry_history.call_period WHERE reported_as=%s
                      AND s>=valid_from AND s<valid_until)
        ON CONFLICT(tx,slot) DO UPDATE SET state='pending',attempted_at=NULL,detail=NULL
        WHERE %s AND wd10_slot.state<>'running'""",
        (call, first, until, call, repair),
    )


def query(call, first, until):
    # Keep all provider fields, even when their meaning or precision is unknown.
    return (
        "SELECT *, count() OVER () AS insights_total, toUnixTimestamp(time) AS insights_slot, "
        "toString(frequency_mhz) AS insights_mhz FROM wsprdaemon.spots "
        f"WHERE upper(tx_sign)={reception.token(call.upper())} "
        f"AND time>=toDateTime({first},'UTC') AND time<toDateTime({until},'UTC') "
        "FORMAT JSONEachRow"
    )


def download(sql):
    url = ENDPOINT + "?" + urlencode({"query": sql})
    with build_opener(reception.FixedEndpoint()).open(url, timeout=24) as response:
        length = response.headers.get("Content-Length")
        if response.status != 200 or (length is None and not response.chunked):
            raise ValueError("WD10 response has no verifiable end")
        received = 0
        while True:
            line = response.readline(MAX_ROW_BYTES + 1)
            if not line:
                break
            received += len(line)
            if len(line) > MAX_ROW_BYTES:
                raise ValueError("WD10 decode exceeds row size limit")
            yield line
        if length is not None and received != int(length):
            raise ValueError("truncated WD10 response")


def decode(line, call, first, until):
    if line.lstrip().startswith(b"Code:"):
        raise ValueError(line[:220].decode(errors="replace"))
    raw = observation.load(line)
    if not isinstance(raw, dict) or "exception" in raw:
        raise ValueError("invalid WD10 decode")
    slot = raw["insights_slot"]
    if type(slot) is not int or slot % 120 or not first <= slot < until:
        raise ValueError("WD10 row outside requested slots")
    if not isinstance(raw["tx_sign"], str) or raw["tx_sign"].upper() != call:
        raise ValueError("WD10 row outside requested callsign")
    for key, limit in (("rx_sign", 32), ("rx_id", 64)):
        if raw[key] is not None and (
            not isinstance(raw[key], str) or len(raw[key]) > limit
        ):
            raise ValueError("invalid WD10 receiver identity")
    for key in ("snr", "power", "code", "drift"):
        if raw[key] is not None and type(raw[key]) is not int:
            raise ValueError(f"invalid WD10 {key}")
    for key in ("dt", "rms_noise", "c2_noise", "rx_lat", "rx_lon", "tx_lat", "tx_lon"):
        if raw.get(key) is not None and type(raw[key]) not in (int, float):
            raise ValueError(f"invalid WD10 {key}")
    for key in ("rx_loc", "tx_loc", "version"):
        if raw[key] is not None and not isinstance(raw[key], str):
            raise ValueError(f"invalid WD10 {key}")
    hz = str(raw["frequency"])
    if not hz.isascii() or not hz.isdecimal() or len(hz) > 20:
        raise ValueError("invalid WD10 frequency")
    mhz = raw["insights_mhz"]
    if mhz is not None and (
        not isinstance(mhz, str) or not Decimal(mhz).is_finite() or Decimal(mhz) <= 0
    ):
        raise ValueError("invalid WD10 fractional frequency")
    # All columns, raw spellings, coordinates, and nullable values remain
    # recoverable. Reject invalid JSONB strings before starting publication.
    total = raw.pop("insights_total")
    if (
        type(total) not in (int, str)
        or not str(total).isascii()
        or not str(total).isdecimal()
    ):
        raise ValueError("invalid WD10 result count")
    total = int(total)
    body = json.dumps(raw, sort_keys=True, ensure_ascii=False, allow_nan=False)
    body.encode("utf-8")
    if "\\u0000" in body:
        raise ValueError("invalid NUL in WD10 row")
    return body, total


def publish(db, call, slots, staged):
    (capture,) = db.execute(
        """INSERT INTO wsprry_history.wd10_capture(tx,first_slot,until_slot,rows_returned)
        VALUES (%s,%s,%s,%s) RETURNING capture_id""",
        (
            call,
            slots[0],
            slots[-1] + 120,
            staged.execute("SELECT coalesce(sum(copies),0) FROM rows").fetchone()[0],
        ),
    ).fetchone()
    counts = Counter()
    for raw_text, copies in staged.execute("SELECT body,copies FROM rows"):
        raw = json.loads(raw_text)
        slot = raw["insights_slot"]
        metres = Decimal(str(raw["band"]))
        site, receiver = (raw["rx_sign"] or "").upper(), raw["rx_id"] or ""
        # Identity is deliberately local. Different payloads in this group are
        # retained for inspection; this grouping does not prove a correction.
        (ident,) = db.execute(
            """INSERT INTO wsprry_history.wd10_group(tx,slot,metres,site,receiver,mode)
            VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT(tx,slot,metres,site,receiver,mode)
            DO UPDATE SET tx=excluded.tx RETURNING id""",
            (call, slot, str(metres), site, receiver, str(raw["code"])),
        ).fetchone()
        source_fields = {
            k: v for k, v in raw.items() if k not in ("insights_slot", "insights_mhz")
        }
        body = dict(
            source_fields,
            id=ident,
            slot=slot,
            band=METRES.get(metres, frequency_band(int(raw["frequency"]) * NS)),
            frequency=int(raw["frequency"]),
            frequency_mhz=raw["insights_mhz"],
            rx_sign=site,
            receiver=receiver,
            tx_sign=call,
            wd_pkt_mode=raw["code"] if slot >= 1772323200 else None,
            wd10_raw=source_fields,
        )
        db.execute(
            """INSERT INTO wsprry_history.extended_revision(id,site,receiver,digest,body,observed_at,parser)
            SELECT %s,%s,%s,sha256(convert_to(b::text,'UTF8')),b,clock_timestamp(),'wd10-v1'
            FROM (VALUES (%s::jsonb)) row(b) ON CONFLICT DO NOTHING""",
            (ident, site, receiver, Jsonb(body)),
        )
        db.execute(
            """INSERT INTO wsprry_history.wd10_member(capture_id,id,site,receiver,digest,copies)
            VALUES (%s,%s,%s,%s,sha256(convert_to(%s::jsonb::text,'UTF8')),%s)""",
            (capture, ident, site, receiver, Jsonb(body), copies),
        )
        counts[slot] += copies
    for slot in slots:
        db.execute(
            """UPDATE wsprry_history.wd10_slot SET state='complete',last_success=clock_timestamp(),
            row_count=%s,capture_id=%s,detail=NULL WHERE tx=%s AND slot=%s""",
            (counts[slot], capture, call, slot),
        )


def work(db, call, transport=download, *, bounds=(0, 4294967280)):
    """Reserve the installation-wide request before I/O. Session death releases the lock."""
    lock = (1465077843, 10)
    if not db.execute("SELECT pg_try_advisory_lock(%s,%s)", lock).fetchone()[0]:
        return False
    try:
        with db.transaction():
            (ready,) = db.execute("""SELECT coalesce(resume_at<=clock_timestamp(),true)
                FROM wsprry_history.rx_provider WHERE source='wd' FOR UPDATE""").fetchone()
            if not ready:
                return False
            jobs = db.execute(
                """SELECT j.slot,j.batch_slots FROM wsprry_history.wd10_slot j
                WHERE tx=%s AND slot>=%s AND slot<%s AND state<>'complete' AND EXISTS (SELECT FROM wsprry_history.call_period
                  WHERE reported_as=j.tx AND j.slot>=valid_from AND j.slot<valid_until)
                ORDER BY attempted_at NULLS FIRST,slot LIMIT 30""",
                (call, *bounds),
            ).fetchall()
            if not jobs:
                return False
            first, size = jobs[0]
            slots = []
            for slot, _ in jobs[:size]:
                if slot != first + len(slots) * 120:
                    break
                slots.append(slot)
            until = slots[-1] + 120
            reception.backoff(db, "wd", 600)
            db.execute(
                """UPDATE wsprry_history.wd10_slot SET state='running',attempted_at=clock_timestamp()
                WHERE tx=%s AND slot=ANY(%s)""",
                (call, slots),
            )
        try:
            # SQLite's temporary on-disk database bounds process memory even for
            # a dense single slot. Nothing reaches PostgreSQL before clean EOF.
            with closing(sqlite3.connect("")) as staged:
                staged.execute(
                    "CREATE TABLE rows(body TEXT PRIMARY KEY, copies INTEGER NOT NULL)"
                )
                expected = None
                received = 0
                for line in transport(query(call, first, until)):
                    body, total = decode(line, call, first, until)
                    if expected is not None and expected != total:
                        raise ValueError("inconsistent WD10 result count")
                    expected = total
                    received += 1
                    staged.execute(
                        """INSERT INTO rows VALUES (?,1) ON CONFLICT(body)
                        DO UPDATE SET copies=copies+1""",
                        (body,),
                    )
                if received != (expected or 0):
                    raise ValueError("incomplete WD10 result count")
                with db.transaction():
                    db.execute("LOCK TABLE wsprry_history.call_period IN SHARE MODE")
                    (authorized,) = db.execute(
                        """SELECT count(*) FROM unnest(%s::bigint[]) s
                        WHERE EXISTS (SELECT FROM wsprry_history.call_period WHERE reported_as=%s
                                      AND s>=valid_from AND s<valid_until)""",
                        (slots, call),
                    ).fetchone()
                    if authorized != len(slots):
                        raise ValueError("WD10 enrollment changed during retrieval")
                    publish(db, call, slots, staged)
        except (
            OSError,
            DataError,
            sqlite3.Error,
            HTTPException,
            ValueError,
            TypeError,
            KeyError,
            ArithmeticError,
        ) as exc:
            if isinstance(exc, HTTPError):
                reception.backoff(
                    db, "wd", reception.retry_delay(exc.headers.get("Retry-After"))
                )
                exc.close()
            db.execute(
                """UPDATE wsprry_history.wd10_slot SET state='error',detail=%s,
                batch_slots=%s WHERE tx=%s AND slot=ANY(%s)""",
                (
                    str(exc).replace("\0", "?")[:400],
                    max(1, len(slots) // 2),
                    call,
                    slots,
                ),
            )
        return True
    finally:
        db.execute("SELECT pg_advisory_unlock(%s,%s)", lock)
