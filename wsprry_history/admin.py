"""Local database-owner operations. Station tokens are never administration credentials."""

import argparse
import json
import os
import secrets
from pathlib import Path

import psycopg

from . import central
from . import handoff as wire


def manage(db, args):
    name = args.action
    if name == "enroll":
        wire.identifier(args.pi)
        db.execute(
            "INSERT INTO wsprry_history.station(pi,label,evidence) VALUES (%s,%s,%s)",
            (args.pi, args.label, args.evidence),
        )
    elif name in ("issue", "rotate"):
        central.issue(db, args.pi, args.file, getattr(args, "previous", None))
    elif name == "disable":
        db.execute(
            "UPDATE wsprry_history.station SET enabled=false WHERE pi=%s", (args.pi,)
        )
    elif name == "revoke":
        db.execute(
            "UPDATE wsprry_history.station_key SET retired=clock_timestamp() WHERE key_id=%s",
            (args.key,),
        )
    elif name == "key-status":
        for row in db.execute(
            """SELECT key_id,expires,first_delivery,CASE WHEN retired IS NOT NULL THEN 'retired'
             WHEN expires<=now() THEN 'expired' WHEN expires<=now()+interval '14 days' THEN 'expiry warning'
             WHEN issued<=now()-interval '60 days' THEN 'rotation due' ELSE 'active' END
             FROM wsprry_history.station_key WHERE pi=%s ORDER BY issued""",
            (args.pi,),
        ):
            print(*row)
    elif name == "restore-hold":
        db.execute("DELETE FROM wsprry_history.ingestion_fence")
        db.execute("UPDATE wsprry_history.station SET enabled=false")
        db.execute(
            "UPDATE wsprry_history.station_key SET retired=coalesce(retired,clock_timestamp())"
        )
        db.execute("UPDATE wsprry_history.pico_grant SET suspended=true")
        db.execute(
            "INSERT INTO wsprry_history.recovery_review(decision,evidence) VALUES('restore hold',%s)",
            (args.evidence,),
        )
    elif name in ("resume", "confirm-grant", "suspect"):
        wire.check(bool(args.evidence))
        if name == "resume":
            result = db.execute(
                "UPDATE wsprry_history.station SET enabled=true WHERE pi=%s RETURNING pi",
                (args.pi,),
            )
        elif name == "confirm-grant":
            result = db.execute(
                "UPDATE wsprry_history.pico_grant SET suspended=false WHERE assignment=%s AND closed IS NULL RETURNING pi",
                (args.assignment,),
            )
        else:
            result = db.execute(
                "UPDATE wsprry_history.station_key SET suspect_from=%s,suspect_until=%s WHERE key_id=%s AND %s::timestamptz<%s::timestamptz RETURNING pi",
                (args.first, args.until, args.key, args.first, args.until),
            )
        row = result.fetchone()
        wire.check(row is not None)
        db.execute(
            "INSERT INTO wsprry_history.recovery_review(pi,decision,evidence) VALUES(%s,%s,%s)",
            (row[0], name, args.evidence),
        )
    elif name == "reconcile":
        with Path(args.file).open("rb") as f:
            data = f.read(65537)
        wire.check(len(data) <= 65536)
        receipt = json.loads(data)
        wire.fields(receipt, "pi batch accepted")
        pi = wire.identifier(receipt["pi"])
        wire.check(
            wire.HASH.fullmatch(receipt["batch"])
            and 0 < len(receipt["accepted"]) <= 256
        )
        missing = 0
        for entry in receipt["accepted"]:
            wire.fields(entry, "id digest status")
            wire.check(
                entry["status"] == "accepted" and wire.HASH.fullmatch(entry["digest"])
            )
            if not db.execute(
                "SELECT 1 FROM wsprry_history.delivery WHERE (pi,id,digest)=(%s,%s,%s)",
                (pi, wire.identifier(entry["id"]), entry["digest"]),
            ).fetchone():
                missing += 1
        decision = (
            "acknowledged data missing; extent unknown"
            if missing
            else "last receipt reconciled"
        )
        db.execute(
            "INSERT INTO wsprry_history.recovery_review(pi,decision,evidence) VALUES(%s,%s,%s)",
            (pi, decision, receipt["batch"]),
        )
        print(decision, missing)
    elif name == "activate":
        value = secrets.token_hex(32)
        fd = os.open(
            args.file, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_EXCL, 0o600
        )
        with os.fdopen(fd, "w") as f:
            f.write(value + "\n")
            f.flush()
            os.fsync(f.fileno())
        db.execute(
            "INSERT INTO wsprry_history.ingestion_fence VALUES(true,%s) ON CONFLICT(singleton) DO UPDATE SET digest=excluded.digest",
            (central.secret_digest(value),),
        )
    elif name == "close":
        db.execute("DELETE FROM wsprry_history.ingestion_fence")
    elif name == "retire":
        scope, n = wire.position("pico", args.position)
        wire.check(bool(args.evidence))
        result = db.execute(
            """UPDATE wsprry_history.pico_grant SET closed=now(),drain_until=now()+interval '7 days',
                last_position=%s,incarnation=%s,retired_evidence=%s WHERE assignment=%s AND closed IS NULL RETURNING pico""",
            (n, scope[3:], args.evidence, args.assignment),
        ).fetchone()
        wire.check(result is not None)
    elif name == "commission":
        wire.enrolled(
            {
                "pi": args.pi,
                "assignments": [
                    {
                        "pico": args.pico,
                        "assignment": args.assignment,
                        "epoch": args.epoch,
                    }
                ],
            }
        )
        db.execute(
            "INSERT INTO wsprry_history.pico_grant(pi,pico,assignment,epoch,commissioned) VALUES(%s,%s,%s,%s,%s)",
            (args.pi, args.pico, args.assignment, args.epoch, args.evidence),
        )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    actions = cli.add_subparsers(dest="action", required=True)
    for name, fields in {
        "enroll": "pi label evidence",
        "issue": "pi file",
        "rotate": "pi previous file",
        "disable": "pi",
        "revoke": "key",
        "key-status": "pi",
        "activate": "file",
        "restore-hold": "evidence",
        "resume": "pi evidence",
        "confirm-grant": "assignment evidence",
        "suspect": "key first until evidence",
        "reconcile": "file",
        "close": "",
        "retire": "assignment position evidence",
        "commission": "pi pico assignment epoch evidence",
    }.items():
        parser = actions.add_parser(name)
        for field in fields.split():
            parser.add_argument(field, type=Path if field == "file" else str)
    args = cli.parse_args()
    with psycopg.connect() as db:
        manage(db, args)


if __name__ == "__main__":
    main()
