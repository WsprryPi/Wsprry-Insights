"""Build a bounded, reproducible analysis from one PostgreSQL snapshot."""

import json
import re

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from . import frequency


def plain(value):
    return json.loads(json.dumps(value, default=str, allow_nan=False))


def inputs(db, executor, first, until):
    with db.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """SELECT * FROM wsprry_history.frequency_input
            WHERE executor_key=%s AND cycle>=%s AND cycle<%s
            ORDER BY cycle,band,frame_key,report->'report_key',report->>'revision' LIMIT %s""",
            (executor, first, until, frequency.MAX_ROWS + 1),
        )
        rows = cur.fetchall()
    if len(rows) > frequency.MAX_ROWS:
        raise ValueError("frequency evidence limit exceeded; select a shorter window")
    return rows


def generation_time(db):
    return db.execute(
        "SELECT floor(extract(epoch FROM transaction_timestamp()))::bigint"
    ).fetchone()[0]


def fitting_rows(rows, until):
    # Closing an epoch after the fitting window preserves that window's historical facts.
    # A shortened enclosure intersecting a frame or a changed approval still differs.
    for row in rows:
        if row["epoch_info"]:
            row["epoch_info"]["until_slot"] = min(
                row["epoch_info"]["until_slot"], until
            )
    return rows


def report(db, executor, first, until, *, publish=False, previous_id=None):
    if not re.fullmatch(r"(pi|pico)\.[0-9a-f]{32}", executor):
        raise ValueError("expected physical executor key pi.ID or pico.ID")
    if (
        first % 120
        or until % 120
        or not 0 <= first < until <= 4294967280
        or until - first > frequency.MAX_SPAN
    ):
        raise ValueError("expected aligned UTC interval of at most 24 hours")
    with db.transaction():
        db.execute(
            "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"
            + ("" if publish else ", READ ONLY")
        )
        now = generation_time(db)
        token = db.execute(
            "SELECT wsprry_history.frequency_token(%s,%s,%s)", (executor, first, until)
        ).fetchone()[0]
        rows = inputs(db, executor, first, until)
        item = db.execute(
            "SELECT to_jsonb(c) FROM wsprry_history.frequency_confirmation c WHERE executor_key=%s",
            (executor,),
        ).fetchone()
        confirmation = item[0] if item else None
        superseded = False
        if confirmation:
            # A later unbound execution, a new boot or a lost assignment cannot attest the old setting.
            superseded = db.execute(
                """SELECT NOT EXISTS (SELECT FROM wsprry_history.frequency_epoch e
                JOIN wsprry_history.pico_grant g ON (g.assignment,'pico.'||g.pico)=(e.assignment,e.executor_key)
                JOIN wsprry_history.station s USING(pi)
                WHERE e.epoch=%s AND e.executor_key=%s AND g.closed IS NULL AND s.enabled
                AND e.first_slot<=%s AND %s<e.until_slot AND NOT EXISTS
                (SELECT FROM wsprry_history.frequency_epoch rival WHERE rival.executor_key=e.executor_key
                 AND rival.epoch<>e.epoch AND rival.first_slot<e.until_slot AND %s<rival.until_slot))
              OR EXISTS (SELECT FROM wsprry_history.transmission_timeline t
                LEFT JOIN wsprry_history.frequency_binding b USING(frame_key,digest)
                WHERE t.executor_key=%s AND (t.planned_ns IS NULL OR t.planned_ns>=%s::numeric*1000000000)
                AND (b.epoch IS DISTINCT FROM %s OR t.boot IS DISTINCT FROM
                 (SELECT boot FROM wsprry_history.frequency_epoch WHERE epoch=%s)))""",
                (
                    confirmation["epoch"],
                    executor,
                    now,
                    now,
                    now,
                    executor,
                    first,
                    confirmation["epoch"],
                    confirmation["epoch"],
                ),
            ).fetchone()[0]
        prior = None
        parent_token = None
        if previous_id is not None:
            entry = db.execute(
                """SELECT executor_key,first_slot,until_slot,result,package,wsprry_history.frequency_token(executor_key,first_slot,until_slot) FROM wsprry_history.frequency_run
              WHERE id=%s AND retain_until>transaction_timestamp() AND estimator=%s""",
                (previous_id, frequency.VERSION),
            ).fetchone()
            if (
                not entry
                or entry[0] != executor
                or entry[2] > first
                or not entry[4]
                or not entry[3].get("suggestion")
            ):
                raise ValueError(
                    "fitting publication unavailable or observation windows overlap"
                )
            if fitting_rows(entry[4]["rows"], entry[2]) != fitting_rows(
                plain(inputs(db, executor, entry[1], entry[2])), entry[2]
            ):
                raise ValueError("fitting evidence changed")
            prior, parent_token = entry[3], entry[5]
        result = frequency.analyze(
            rows, confirmation, now, superseded=superseded, previous=prior
        )
        result.update(
            executor_key=executor,
            first_slot=first,
            until_slot=until,
            generated=now,
            previous_id=previous_id,
        )
        result = plain(result)
        if publish:
            package = plain(
                {
                    "rows": rows,
                    "confirmation": confirmation,
                    "token": token,
                    "superseded": superseded,
                    "estimator": frequency.VERSION,
                    "previous_id": previous_id,
                }
            )
            if len(json.dumps(package).encode()) > 16 * 1024 * 1024:
                raise ValueError("publication exceeds 16 MiB; select a shorter window")
            result["id"] = db.execute(
                """INSERT INTO wsprry_history.frequency_run
              (executor_key,first_slot,until_slot,expires_at,retain_until,token,estimator,result,package,parent_id,parent_token)
              VALUES(%s,%s,%s,to_timestamp(%s),transaction_timestamp()+interval '30 days',%s,%s,%s,%s,%s,%s) RETURNING id""",
                (
                    executor,
                    first,
                    until,
                    int(result["expires"]),
                    token,
                    frequency.VERSION,
                    Jsonb(result),
                    Jsonb(package),
                    previous_id,
                    parent_token,
                ),
            ).fetchone()[0]
        return result


def review(db, run_id):
    """Reproduce the stored calculation, but expose settings only through current validity."""
    with db.transaction():
        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        record = db.execute(
            """SELECT a.validity,a.suggestion,r.result,
           CASE WHEN r.retain_until>now() THEN r.package END,r.parent_id,
           CASE WHEN fit.retain_until>now() AND fit.package IS NOT NULL THEN fit.result END
           FROM wsprry_history.frequency_run r JOIN wsprry_history.frequency_advisory a USING(id)
           LEFT JOIN wsprry_history.frequency_run fit ON fit.id=r.parent_id WHERE r.id=%s""",
            (run_id,),
        ).fetchone()
        if not record:
            raise ValueError("unknown frequency publication")
        validity, suggestion, result, package, parent_id, prior = record
        summary = {
            "id": run_id,
            "validity": validity,
            "reproducible": False,
            "reasons": result["reasons"],
            "suggestion": None,
        }
        if (
            not package
            or package["estimator"] != frequency.VERSION
            or (parent_id and not prior)
        ):
            return summary
        rows = package["rows"]
        for row in rows:
            for field in ("nominal_nhz", "placement_nhz", "dial_nhz"):
                if row[field] is not None:
                    row[field] = frequency.num(row[field])
        replay = plain(
            frequency.analyze(
                rows,
                package["confirmation"],
                result["generated"],
                superseded=package["superseded"],
                previous=prior,
            )
        )
        summary["reproducible"] = all(result.get(k) == v for k, v in replay.items())
        if summary["reproducible"]:
            summary["suggestion"] = suggestion
        return summary
