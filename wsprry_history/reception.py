"""Bounded, station-scoped reception windows. Each traversal starts at its beginning."""

import re
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, build_opener

from psycopg.types.json import Jsonb

from . import feed, observation

RPM = {"live": 12, "wd": 6}
PAGE = 500
MAX_PAGES = 4
MAX_BYTES = 2 * 1024 * 1024
MAX_SECONDS = 24
EXT = (
    "receiver",
    "wd_pkt_mode",
    "frequency_mhz",
    "dt",
    "metric",
    "c2_noise",
    "rms_noise",
    "ov_count",
    "rx_status",
)
LANES = ("live", "recent", "backfill")


class Partial(ValueError):
    """The traversal could not establish positive exhaustion."""


class ScopeChanged(ValueError):
    """Enrollment changed during this traversal."""


class Deferred(ValueError):
    """Wait for the shared provider budget or backoff."""


class FixedEndpoint(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError("unexpected provider redirect")


def reserve(db, source):
    """Commit before network I/O, including failed or interrupted requests."""
    with db.transaction():
        gate = db.execute(
            """SELECT resume_at > clock_timestamp() FROM wsprry_history.rx_provider
            WHERE source=%s FOR UPDATE""",
            (source,),
        ).fetchone()
        db.execute(
            """DELETE FROM wsprry_history.rx_request WHERE source=%s
            AND started_at<=clock_timestamp()-interval '60 seconds'""",
            (source,),
        )
        n = db.execute(
            "SELECT count(*) FROM wsprry_history.rx_request WHERE source=%s", (source,)
        ).fetchone()[0]
        if gate[0] or n >= RPM[source]:
            raise Deferred("provider budget or backoff")
        db.execute(
            "INSERT INTO wsprry_history.rx_request(source) VALUES (%s)", (source,)
        )


def backoff(db, source, delay):
    db.execute(
        """UPDATE wsprry_history.rx_provider SET resume_at=greatest(resume_at,
        clock_timestamp()+%s*interval '1 second') WHERE source=%s""",
        (delay, source),
    )


def retry_delay(value):
    if value and value.isascii() and value.isdigit():
        return max(60, min(int(value[:12]), 2147483647))
    try:
        return max(
            60,
            int(
                (
                    parsedate_to_datetime(value) - datetime.now(timezone.utc)
                ).total_seconds()
            )
            + 1,
        )
    except (TypeError, ValueError, OverflowError):
        return 60


def token(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[a-zA-Z0-9_./<>-]{1,64}", value
    ):
        raise ValueError("unsupported enrollment token")
    return "'" + value + "'"


def query(source, slot, band, scope, cursor, limit):
    feed.validate_window(slot, band)
    calls = ",".join(token(v) for v in scope["calls"])
    where = [
        f"band={band}",
        f"time>=toDateTime({slot},'UTC')",
        f"time<toDateTime({slot + 120},'UTC')",
        f"tx_sign IN ({calls})",
    ]
    columns = (
        "toString(id) AS spot_id,toUnixTimestamp(time) AS slot,band,rx_sign,rx_loc,tx_sign,tx_loc,"
        "toString(frequency) AS hz,power,snr,drift,version,code"
    )
    table, order = "wspr.rx", "id"
    if source == "wd":
        table, order = "wsprdaemon.rx_ext", "(id,rx_sign,receiver)"
        pairs = ",".join(f"({token(s)},{token(r)})" for s, r in scope["receivers"])
        where.append(f"(rx_sign,receiver) IN ({pairs})")
        columns += ",receiver,wd_pkt_mode,toString(frequency_mhz) AS mhz,dt,metric,c2_noise,rms_noise,ov_count,rx_status"
    if cursor:
        after = (
            str(cursor[0])
            if source == "live"
            else f"({cursor[0]},{token(cursor[1])},{token(cursor[2])})"
        )
        where.append(f"{order}>{after}")
    return f"SELECT {columns} FROM {table} WHERE {' AND '.join(where)} ORDER BY {order} LIMIT {limit} FORMAT JSON"


def download(source, sql, remaining, deadline):
    if source != "live":
        raise ValueError("use the WD10 per-callsign collector for direct reception")
    url = feed.ENDPOINT + "?" + urlencode({"query": sql})
    if len(url) > 16000:
        raise Partial("enrollment exceeds bounded query size")
    timeout = deadline - time.monotonic()
    if timeout <= 0:
        raise Partial("traversal deadline")
    with build_opener(FixedEndpoint()).open(url, timeout=min(8, timeout)) as response:
        if response.status != 200:
            raise ValueError("incomplete provider response")
        data = bytearray()
        while len(data) <= remaining and time.monotonic() < deadline:
            chunk = response.read1(min(65536, remaining + 1 - len(data)))
            if not chunk:
                break
            data.extend(chunk)
        if len(data) > remaining or time.monotonic() >= deadline:
            raise Partial("traversal byte or wall-time limit")
        length = response.headers.get("Content-Length")
        if length is not None and len(data) != int(length):
            raise Partial("truncated provider response")
        return bytes(data)


def parse(source, raw, slot, band, scope):
    if not isinstance(raw, dict):
        raise TypeError("invalid decode row")
    extra = {}
    if source == "wd":
        raw = dict(raw)
        for key in EXT:
            extra[key] = raw.pop("mhz" if key == "frequency_mhz" else key)
        if [raw.get("rx_sign"), extra["receiver"]] not in scope["receivers"]:
            raise ValueError("receiver outside roster")
        token(extra["receiver"])
        mhz = extra["frequency_mhz"]
        if (
            not isinstance(mhz, str)
            or not re.fullmatch(r"[0-9]{1,6}(\.[0-9]{1,17})?", mhz)
            or Decimal(mhz) <= 0
        ):
            raise ValueError("invalid fractional frequency")
        for key in ("dt", "c2_noise", "rms_noise"):
            if type(extra[key]) not in (int, float):
                raise TypeError("invalid receiver measurement")
        for key in ("metric", "wd_pkt_mode", "ov_count"):
            if type(extra[key]) is not int:
                raise TypeError("invalid receiver integer")
        if not (
            0 <= extra["ov_count"] < 2**32
            and -(2**31) <= extra["metric"] < 2**31
            and -128 <= extra["wd_pkt_mode"] < 128
        ):
            raise ValueError("extended field out of range")
        if not isinstance(extra["rx_status"], str) or len(extra["rx_status"]) > 128:
            raise ValueError("invalid receiver status")
        extra["rx_status"].encode("utf-8")
    row = feed.parse_row(raw, slot, band)
    if row["tx_sign"] not in scope["calls"]:
        raise ValueError("transmitter outside enrolled query")
    if any(
        len(v) > 256 or "\0" in v
        for v in [*row.values(), *extra.values()]
        if isinstance(v, str)
    ):
        raise ValueError("unbounded or invalid decode field")
    row.update(extra)
    return row


def check_scope(db, source, slot, band, scope):
    current = db.execute(
        "SELECT wsprry_history.rx_scope(%s,%s,%s)", (slot, band, source)
    ).fetchone()[0]
    if current != scope:
        raise ScopeChanged("enrollment changed")


def traverse(db, source, slot, band, scope, meter, transport, page_size):
    deadline = time.monotonic() + MAX_SECONDS
    cursor, rows = None, []
    lookahead = None
    for _ in range(MAX_PAGES):
        sql = query(source, slot, band, scope, cursor, page_size + 1)
        check_scope(db, source, slot, band, scope)
        reserve(db, source)
        meter["requests"] += 1
        data = transport(source, sql, MAX_BYTES - meter["bytes"], deadline)
        meter["bytes"] += len(data)
        if meter["bytes"] > MAX_BYTES or time.monotonic() >= deadline:
            raise Partial("traversal byte or wall-time limit")
        doc = observation.load(data)
        page = doc["data"]
        if (
            not isinstance(page, list)
            or type(doc["rows"]) is not int
            or len(page) != doc["rows"]
            or len(page) > page_size + 1
            or "exception" in doc
        ):
            raise Partial("unproven response envelope")
        if lookahead is not None and (not page or page[0] != lookahead):
            raise Partial("source changed across pagination boundary")
        previous = cursor
        for idx, raw in enumerate(page):
            row = parse(source, raw, slot, band, scope)
            key = (
                (row["id"],)
                if source == "live"
                else (row["id"], row["rx_sign"], row["receiver"])
            )
            if previous is not None and key <= previous:
                raise Partial("duplicate or unordered pagination key")
            previous = key
            if idx < page_size:
                rows.append(row)
                cursor = key
        if time.monotonic() >= deadline:
            raise Partial("traversal deadline")
        if len(page) <= page_size:
            return rows
        lookahead = page[-1]
    raise Partial("dense window exceeded total page budget")


def plan(db, first, until, lane, *, historical_direct=False):
    if (
        lane not in LANES
        or first % 120
        or until % 120
        or not 0 <= first < until <= 4294967280
        or until - first > 7 * 86400
    ):
        raise ValueError("expected aligned nonempty range of at most seven days")
    db.execute(
        """INSERT INTO wsprry_history.rx_scan(source,slot,band,scope,scope_digest,lane,state,detail)
      SELECT source,s,band,scope,sha256(convert_to(scope::text,'UTF8')),%s,
        CASE WHEN source='wd' AND scope->'receivers'='[]' THEN 'unavailable' ELSE 'pending' END,
        CASE WHEN source='wd' AND scope->'receivers'='[]' THEN 'no dated receiver roster' END FROM (
        SELECT DISTINCT s,c.band FROM generate_series(%s::bigint,%s::bigint-120,120) s
        JOIN wsprry_history.call_period c ON s>=valid_from AND s<valid_until) periods
      CROSS JOIN (SELECT 'live' AS source UNION ALL SELECT 'wd' WHERE %s) providers
      CROSS JOIN LATERAL (SELECT wsprry_history.rx_scope(s,band,source) AS scope) f
      ON CONFLICT (source,slot,band,scope_digest,lane) DO UPDATE SET state=excluded.state,detail=excluded.detail,retry_at=NULL,attempts=0
      WHERE rx_scan.state='obsolete' OR (rx_scan.lane='backfill' AND rx_scan.state<>'running')""",
        (lane, first, until, historical_direct),
    )


def schedule(db, now):
    end = int(now) // 120 * 120
    with db.transaction():
        db.execute(
            """UPDATE wsprry_history.rx_scan SET state='partial',detail='recent traversal horizon elapsed'
          WHERE lane<>'backfill' AND slot<%s AND state IN ('pending','running','deferred')""",
            (end - 86400 - 120,),
        )
        plan(db, end - 120, end, "live")
        plan(db, end - 86400, end, "recent")


def retain(db, source, rows, scan_id):
    if not rows:
        return
    if source == "live":
        stmt = """INSERT INTO wsprry_history.spot_revision(id,body,observed_at,digest,parser,first_scan)
           SELECT (b->>'id')::numeric,b,statement_timestamp(),sha256(convert_to(b::text,'UTF8')),'wspr-rx-v1',%s
           FROM jsonb_array_elements(%s) b ON CONFLICT (id,digest) DO UPDATE SET first_scan=excluded.first_scan
           WHERE spot_revision.first_scan IS NULL"""
    else:
        stmt = """INSERT INTO wsprry_history.extended_revision(id,site,receiver,digest,body,observed_at,first_scan)
          SELECT (b->>'id')::numeric,b->>'rx_sign',b->>'receiver',sha256(convert_to(b::text,'UTF8')),b,statement_timestamp(),%s
          FROM jsonb_array_elements(%s) b ON CONFLICT DO NOTHING"""
    db.execute(stmt, (scan_id, Jsonb(rows)))


def work(db, source, lane, transport=download, page_size=PAGE):
    """One session lock per provider. A killed owner leaves a retryable running attempt."""
    lock = (1465077843, ("live", "wd").index(source))
    if not db.execute("SELECT pg_try_advisory_lock(%s,%s)", lock).fetchone()[0]:
        return False
    try:
        db.execute(
            """UPDATE wsprry_history.rx_scan SET state='partial',detail='interrupted at retry limit',
            retry_at='infinity' WHERE source=%s AND state='running' AND attempts>=4""",
            (source,),
        )
        job = db.execute(
            """SELECT scan_id,slot,band,scope FROM wsprry_history.rx_scan j
          WHERE source=%s AND lane=%s AND (retry_at IS NULL OR retry_at<=clock_timestamp())
          AND state NOT IN ('obsolete','unavailable') AND (state<>'complete' OR lane='recent')
          AND (lane='backfill' OR slot>=extract(epoch FROM now())-86400-120)
          AND NOT EXISTS (SELECT FROM wsprry_history.rx_provider p WHERE p.source=j.source
            AND p.resume_at>clock_timestamp())
          ORDER BY attempted_at NULLS FIRST,slot DESC,band LIMIT 1""",
            (source, lane),
        ).fetchone()
        if not job:
            return False
        ident, slot, band, scope = job
        db.execute(
            """UPDATE wsprry_history.rx_scan SET state='running',attempts=attempts+1,attempted_at=clock_timestamp(),
             detail=NULL WHERE scan_id=%s""",
            (ident,),
        )
        meter = {"requests": 0, "bytes": 0}
        state, detail, delay = "complete", None, 3600
        try:
            check_scope(db, source, slot, band, scope)
            if source == "wd" and not scope["receivers"]:
                state, detail = "unavailable", "no dated receiver roster"
            else:
                rows = traverse(
                    db, source, slot, band, scope, meter, transport, page_size
                )
                with db.transaction():
                    db.execute(
                        "LOCK TABLE wsprry_history.call_period, wsprry_history.receiver_period IN SHARE MODE"
                    )
                    check_scope(db, source, slot, band, scope)
                    retain(db, source, rows, ident)
                    db.execute(
                        """UPDATE wsprry_history.rx_scan SET state='complete',attempts=0,detail=NULL,last_success=clock_timestamp(),
                      retry_at=clock_timestamp()+interval '1 hour',requests=%s,bytes_read=%s,row_count=%s
                      WHERE scan_id=%s""",
                        (meter["requests"], meter["bytes"], len(rows), ident),
                    )
                return True
        except ScopeChanged as exc:
            state, detail = "obsolete", str(exc)
        except HTTPError as exc:
            state, detail, delay = (
                "error",
                f"provider HTTP {exc.code}",
                retry_delay(exc.headers.get("Retry-After")),
            )
            if exc.code in (401, 403, 429) or exc.code >= 500:
                backoff(db, source, delay)
            exc.close()
        except Deferred as exc:
            state, detail, delay = (
                "partial" if meter["requests"] else "deferred",
                str(exc),
                60,
            )
        except (
            OSError,
            HTTPException,
            ValueError,
            TypeError,
            KeyError,
            InvalidOperation,
        ) as exc:
            state = "partial" if isinstance(exc, Partial) else "error"
            detail, delay = (
                str(exc)
                .replace("\0", "?")
                .encode("utf-8", "backslashreplace")
                .decode()[:400],
                120,
            )
            if isinstance(exc, (OSError, HTTPException)):
                backoff(db, source, 60)
        db.execute(
            """UPDATE wsprry_history.rx_scan SET state=%s,detail=%s,requests=%s,bytes_read=%s,
          attempts=greatest(0,attempts-%s),retry_at=CASE WHEN attempts>=4 AND %s THEN 'infinity'::timestamptz
          ELSE clock_timestamp()+%s*interval '1 second' END WHERE scan_id=%s""",
            (
                state,
                detail,
                meter["requests"],
                meter["bytes"],
                int(state == "deferred"),
                state != "deferred",
                delay,
                ident,
            ),
        )
        return True
    finally:
        db.execute("SELECT pg_advisory_unlock(%s,%s)", lock)


def poll(db, once=False, wd10_call=None):
    from . import wd10
    from .association import reconcile

    last = None
    while True:
        now = time.time()
        if int(now) // 120 != last:
            schedule(db, now)
            if wd10_call:
                cutoff = wd10.cutoff(now)
                wd10.plan(db, wd10_call, cutoff - 86400, cutoff)
            last = int(now) // 120
        for lane in LANES:
            work(db, "live", lane)
        if wd10_call:
            wd10.work(db, wd10_call)
        reconcile(db)
        if once:
            return
        time.sleep(5)
