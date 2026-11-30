"""Inspect station provisioning without opening its SQLite queue or contacting the collector."""

import argparse
import os
import stat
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
    for name in ("reader.json", "forwarder.json", "credentials/token"):
        path = base / name
        if not os.path.lexists(path):
            missing.append(name)
            continue
        try:
            if name.endswith(".json"):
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
        except (ValueError, TypeError, KeyError, OSError) as exc:
            raise ValueError(f"invalid {name}") from exc
    if len(set(values.values())) > 1:
        raise ValueError("reader and forwarder Pi identities differ")
    return enabled, missing


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--gate", action="store_true", help=argparse.SUPPRESS)
    args = cli.parse_args()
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
            READY.touch(mode=0o600)
        print("locally provisioned; inspect wsprry_history.station status as the forwarder for last durable acceptance")


if __name__ == "__main__":
    main()
