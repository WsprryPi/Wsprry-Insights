"""Inspect station provisioning without opening its SQLite queue or contacting the collector."""

import argparse
import grp
import json
import os
import pwd
import sqlite3
import stat
import subprocess
import sys
from pathlib import Path

from . import central, delivery, handoff, station

READY = Path("/run/wsprry-history-provisioned/ready")


def safe(path, directory=False, mode=None):
    info = path.lstat()
    valid = stat.S_ISDIR if directory else stat.S_ISREG
    if (not valid(info.st_mode) or info.st_uid or info.st_mode & 0o022
            or mode is not None and stat.S_IMODE(info.st_mode) != mode):
        raise ValueError(f"unsafe {path}")


def accessible(name, base, files):
    user = pwd.getpwnam(station.READER if name == "reader.json" else station.FORWARDER)
    groups = set(os.getgrouplist(user.pw_name, user.pw_gid))
    if name == "reader.json":
        groups.add(grp.getgrnam(station.CLIENTS).gr_gid)
    for target, bit in [(base, 1), *((path, 4) for path in files)]:
        st = target.stat()
        shift = 3 if st.st_gid in groups else 0
        handoff.check(st.st_mode & (bit << shift))


def inspect():
    base = station.CONFIG
    missing = []
    values = {}
    safe(base, directory=True)
    safe(base / "credentials", directory=True, mode=0o700)
    choice = base / "forwarding.enabled"
    enabled = os.path.lexists(choice)
    if enabled:
        safe(choice)
    from . import destination
    managed = destination.current()
    if managed:
        # Capture has its own trusted local identity and remains available while delivery waits.
        destination.bundle(managed)
        accessible("reader.json", base, [base / "reader.json"])
        return enabled, []
    backup = base / "credentials/token.previous"
    if os.path.lexists(backup):
        safe(backup, mode=0o600)
    for name in ("reader.json", "forwarder.json", "credentials/token"):
        path = base / name
        if not os.path.lexists(path):
            missing.append(name)
            continue
        try:
            if name.endswith(".json"):
                safe(path)
                c = station.config(name)
                values[name] = c["pi"]
                if name == "reader.json":
                    handoff.enrolled(c)
                else:
                    handoff.fields(c, "pi endpoint ca")
                    handoff.identifier(c["pi"])
                    ca = c["ca"]
                    handoff.check(ca in (None, str(base / "collector-ca.pem")))
                    if ca and not os.path.lexists(ca):
                        missing.append("collector-ca.pem")
                        ca = None
                    if ca:
                        safe(Path(ca))
                    delivery.endpoint(c["endpoint"], ca).close()
            else:
                safe(path, mode=0o600)
                with path.open("rb") as handle:
                    data = handle.read(99)
                handoff.check(central.BEARER.fullmatch(data.decode("ascii").removesuffix("\n")))
            if name.endswith(".json"):
                targets = [path]
                if name == "forwarder.json" and ca:
                    targets.append(Path(ca))
                accessible(name, base, targets)
        except (ValueError, TypeError, KeyError, OSError) as exc:
            raise ValueError(f"invalid {name}") from exc
    if len(set(values.values())) > 1:
        raise ValueError("reader and forwarder Pi identities differ")
    return enabled, missing


def last_acceptance(details=False):
    station.accounts(station.FORWARDER)
    path = station.STATE / "queue.sqlite"
    if not path.exists():
        print("null" if details else "last durable central acceptance: none recorded")
        return
    # Do not create a spool, migrate it, or write pragmas from a status query.
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2) as db:
        from . import destination
        managed = destination.current()
        pi = managed["pi"] if managed else station.forward_config()["pi"]
        handoff.check(db.execute("SELECT pi FROM identity").fetchall() == [(pi,)])
        last = db.execute("SELECT max(last_success) FROM delivery_status").fetchone()[0]
        if details or managed:
            result = {"time": last, "origin": None, "remote": None, "remote_revision": None}
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='delivery_origin'").fetchone():
                row = db.execute("SELECT origin FROM delivery_origin WHERE singleton=1").fetchone()
                result["origin"] = row[0] if row else None
                row = db.execute("SELECT revision,status FROM delivery_attempt WHERE singleton=1").fetchone()
                if row:
                    result["remote_revision"], result["remote"] = row
            if details:
                print(json.dumps(result))
                return
            if managed["pending"] or result["origin"] != managed["active"]:
                last = None
    print("last durable central acceptance (Unix UTC):", last if last is not None else "none recorded")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--gate", action="store_true", help=argparse.SUPPRESS)
    cli.add_argument("--last-acceptance", action="store_true", help=argparse.SUPPRESS)
    cli.add_argument("--delivery-details", action="store_true", help=argparse.SUPPRESS)
    args = cli.parse_args()
    if args.last_acceptance or args.delivery_details:
        try:
            last_acceptance(args.delivery_details)
        except (sqlite3.Error, OSError, ValueError, KeyError) as exc:
            sys.exit(f"unable to read retained queue status: {exc}")
        return
    if args.gate:
        READY.unlink(missing_ok=True)
    try:
        enabled, missing = inspect()
    except (OSError, ValueError, TypeError, KeyError) as exc:
        sys.exit(f"station configuration error: {exc}")
    if not enabled:
        print("installed, forwarding off")
    elif missing:
        print("installed, awaiting enrollment (missing " + ", ".join(missing) + ")")
    else:
        if args.gate:
            from . import destination, provision
            value = destination.bundle(destination.current())
            provision.replace(READY.parent, "delivery", handoff.encode(value))
            READY.touch(mode=0o600)
        from . import destination
        managed = destination.current()
        print("installed, awaiting destination enrollment" if managed and managed["pending"] else "locally provisioned", flush=True)
        if not args.gate:
            if not station.STATE.exists():
                print("last durable central acceptance: none recorded")
            else:
                subprocess.run(["runuser", "-u", station.FORWARDER, "--", sys.executable, "-I", "-m",
                                "wsprry_history.install_status", "--last-acceptance"], check=True)


if __name__ == "__main__":
    main()
