"""Wsprry Insights collection and reporting commands. Connection settings use standard libpq environment variables."""

import argparse
import json
import re
import sys
from contextlib import nullcontext
from datetime import datetime, timezone

from . import feed, observation, reception


def station(value):
    if not re.fullmatch("[0-9a-f]{32}", value):
        raise argparse.ArgumentTypeError(
            "expected the enrolled Pi's 32-character lowercase hex executor ID"
        )
    return value


def utc_slot(value):
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if t.utcoffset() != timezone.utc.utcoffset(t) or t.second or t.microsecond or t.minute % 2:
            raise ValueError()
        return int(t.timestamp())
    except (ValueError, OverflowError):
        raise argparse.ArgumentTypeError("expected an even UTC minute, e.g. 2025-01-01T00:04:00Z") from None


def print_report(db, args):
    from .storage import report

    result = report(db, args.slot, args.band, args.tolerance_hz, args.sources, args.station_only)
    print(json.dumps(result, indent=2))


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="initialize the collector schema in the selected PostgreSQL database")
    advisory = commands.add_parser("frequency", help="analyze a bounded frame/reception window")
    advisory.add_argument("--executor", required=True)
    advisory.add_argument("--from", dest="first", type=utc_slot, required=True)
    advisory.add_argument("--until", type=utc_slot, required=True)
    advisory.add_argument("--publish", action="store_true", help="archive the analysis in the Insights database")
    advisory.add_argument("--evaluate", type=int, metavar="PRIOR_ID", help="evaluate a separately applied change")
    review = commands.add_parser("frequency-review", help="reproduce a retained frequency publication")
    review.add_argument("id",type=int)
    worker = commands.add_parser("reconcile", help="publish pending frame/reception windows without network access")
    worker.add_argument("--limit", type=int, default=32)
    poll = commands.add_parser("poll", help="schedule recent reception windows and process queued work")
    poll.add_argument("--once", action="store_true", help="run one scheduling pass")
    backfill = commands.add_parser("backfill", help="queue a bounded historical UTC interval")
    backfill.add_argument("--from", dest="first", type=utc_slot, required=True)
    backfill.add_argument("--until", type=utc_slot, required=True)
    backfill.add_argument("--once", action="store_true", help="attempt one WD10 request inside the queued interval")
    for command in (poll, backfill):
        command.add_argument("--wd10", metavar="CALL",type=str.upper, help="collect WD10 for this enrolled transmitter spelling")
    backfill.add_argument("--repair", action="store_true", help="explicitly revisit completed WD10 slots")
    for name in ("capture", "ingest", "fetch", "report", "collect"):
        p = commands.add_parser(name)
        if name in ("capture", "ingest", "collect"):
            p.add_argument("--pi", type=station, required=True)
        if name == "capture":
            p.add_argument("--native-position")
            p.add_argument("--pico-position")
        if name in ("collect", "ingest"):
            p.add_argument("pages", help="trusted major-1 NDJSON pages, or - for standard input")
        if name in ("collect", "fetch", "report"):
            p.add_argument("--slot", type=utc_slot, required=True)
            p.add_argument("--band", type=int, required=True, choices=sorted(feed.BANDS))
        if name in ("collect", "report"):
            p.add_argument("--sources", choices=("live", "wd", "both"), default="live")
            p.add_argument("--station-only", action="store_true", help="use the dashboard's station-relevant report scope")
            p.add_argument("--tolerance-hz", type=int, choices=range(1001), metavar="0..1000", default=5)
    args = cli.parse_args(argv)
    if args.command == "capture":
        for page in observation.capture(args.pi, args.native_position, args.pico_position):
            print(json.dumps(page, separators=(",", ":")), flush=True)
        return
    import psycopg

    from . import storage

    try:
        with psycopg.connect(autocommit=True) as db:
            if args.command == "frequency-review":
                from .frequency_report import review

                print(json.dumps(review(db,args.id),indent=2))
                return
            if args.command == "frequency":
                from .frequency_report import report

                print(json.dumps(report(db, args.executor, args.first, args.until,
                                        publish=args.publish, previous_id=args.evaluate), indent=2))
                return
            if args.command == "reconcile":
                from .association import reconcile

                print(json.dumps({"windows": reconcile(db, args.limit)}))
                return
            if args.command == "poll":
                return reception.poll(db, args.once, args.wd10)
            if args.command == "backfill":
                if args.wd10:
                    from . import wd10
                    wd10.plan(db, args.wd10, args.first, args.until, repair=args.repair)
                    if args.once:
                        wd10.work(db,args.wd10,bounds=(args.first,args.until))
                    return
                if args.repair or args.once:
                    raise ValueError("--repair and --once require --wd10 CALL")
                return reception.plan(db, args.first, args.until, "backfill")
            if args.command == "init":
                storage.initialize(db)
                return
            if args.command in ("ingest", "collect"):
                with (
                    nullcontext(sys.stdin.buffer) if args.pages == "-" else open(args.pages, "rb")
                ) as stream:
                    result = storage.ingest(db, args.pi, observation.pages(stream))
                if args.command == "ingest":
                    print(json.dumps(result))
            if args.command in ("fetch", "collect"):
                try:
                    storage.refresh(db, args.slot, args.band)
                except ValueError:
                    if args.command == "collect":
                        print_report(db, args)
                    raise
            if args.command in ("report", "collect"):
                print_report(db, args)
    except psycopg.Error as exc:
        raise ValueError(str(exc)) from exc


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError) as exc:
        sys.exit(f"Insights: {exc}")
