"""Local database-owner operations. Station tokens are never administration credentials."""

import argparse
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
