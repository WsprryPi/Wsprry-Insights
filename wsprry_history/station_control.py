"""Local administrator interface to the installed Insights station workers."""

import argparse
import fcntl
import json
import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

from . import install_status, station

READER = station.READER + ".service"
FORWARDER = station.FORWARDER + ".service"
UNITS = (READER, FORWARDER)
LOCK = Path("/run/wsprry-history-install.lock")


class ControlError(Exception):
    """A public, secret-free failure code."""


def systemctl(*args):
    result = subprocess.run(["/usr/bin/systemctl", *args], capture_output=True, text=True, timeout=45)
    if result.returncode:
        raise ControlError("unit_operation_failed")
    return result.stdout.strip()


def properties(unit):
    keys = ("LoadState", "ActiveState", "UnitFileState")
    output = systemctl("show", *(f"--property={key}" for key in keys), unit)
    values = dict(line.split("=", 1) for line in output.splitlines())
    if values.get("LoadState") != "loaded" or not values.get("ActiveState"):
        raise ControlError("unit_unavailable")
    return values


def marker():
    path = station.CONFIG / "forwarding.enabled"
    if os.path.lexists(path):
        install_status.safe(path)
        return True
    return False


def save_choice(enabled):
    if enabled == marker():
        return
    path = station.CONFIG / "forwarding.enabled"
    if enabled:
        with path.open("xb"):
            pass
    else:
        path.unlink()
    fd = os.open(station.CONFIG, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def enrollment():
    try:
        _, missing = install_status.inspect()
    except (OSError, ValueError, TypeError, KeyError) as exc:
        # inspect() only emits these fixed file labels. Never echo nested errors or contents.
        labels = ("reader.json", "forwarder.json", "credentials/token")
        invalid = next((name for name in labels if str(exc) == f"invalid {name}"), None)
        return "invalid", [], invalid
    return ("pending" if missing else "ready"), missing, None


def last_acceptance():
    # Keep the SQLite read in the existing restricted forwarder context.
    if not station.STATE.exists():
        return None
    result = subprocess.run(
        ["/usr/sbin/runuser", "-u", station.FORWARDER, "--", sys.executable, "-I", "-m",
         "wsprry_history.install_status", "--last-acceptance"],
        capture_output=True, text=True, timeout=5)
    stamp = result.stdout.strip().removeprefix("last durable central acceptance (Unix UTC): ")
    return int(stamp) if not result.returncode and stamp.isascii() and stamp.isdecimal() else None


def snapshot():
    state, missing, invalid = enrollment()
    reader, forwarder = (properties(unit) for unit in UNITS)
    return dict(forwarding=marker(), enrollment=state, missing=missing, invalid_input=invalid,
                reader=reader["ActiveState"], forwarder=forwarder["ActiveState"],
                forwarder_boot=forwarder["UnitFileState"], producer="unknown",
                last_acceptance_unix=last_acceptance() if state == "ready" else None)


def apply(enabled, boot, start):
    """Run with the shared installation lock held. start is the set of workers to restore."""
    state, _, _ = enrollment()
    if enabled and state == "invalid":
        raise ControlError("invalid_configuration")
    for unit in UNITS:
        properties(unit)
    save_choice(enabled)
    if not enabled or state == "pending":
        systemctl("stop", FORWARDER, READER)
    action = "enable" if boot else "disable"
    if properties(FORWARDER)["UnitFileState"] != ("enabled" if boot else "disabled"):
        systemctl(action, FORWARDER)
    if enabled and state == "ready" and start:
        systemctl("start", *start)
        if FORWARDER in start and READER not in start:
            systemctl("stop", READER)
    result = snapshot()
    if result["forwarding"] != enabled or result["forwarder_boot"] != ("enabled" if boot else "disabled"):
        raise ControlError("incomplete_transition")
    expected = set(start) if enabled and state == "ready" else set()
    for unit, field in ((READER, "reader"), (FORWARDER, "forwarder")):
        if result[field] != ("active" if unit in expected else "inactive"):
            raise ControlError("incomplete_transition")
    return result


@contextmanager
def lease(mutate):
    # After a reboot the volatile lock may not exist yet. A status read creates nothing.
    if not mutate and not LOCK.exists():
        yield
        return
    with LOCK.open("a" if mutate else "r") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX if mutate else fcntl.LOCK_SH)
        yield


def execute(operation):
    if os.geteuid():
        raise ControlError("permission_denied")
    mutate = operation != "status"
    with lease(mutate):
        base = station.CONFIG
        if not base.exists():
            raise ControlError("not_installed")
        install_status.safe(base, directory=True)
        if any(os.path.lexists(base / name) for name in ("station-pending.json", "station-pending.hold")):
            raise ControlError("installation_incomplete")
        record = base / "station-install.json"
        if not os.path.lexists(record):
            raise ControlError("not_installed")
        install_status.safe(record)
        if json.loads(record.read_bytes()).get("role") != "station":
            raise ControlError("invalid_installation")
        if not mutate:
            return snapshot()
        enabled = operation == "enable"
        return apply(enabled, enabled, UNITS if enabled else ())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("status", "enable", "disable"))
    args = parser.parse_args()
    try:
        result = execute(args.operation)
    except ControlError as exc:
        error = str(exc)
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        error = "unavailable"
    else:
        print(json.dumps(dict(version=1, ok=True, **result)))
        return
    print(json.dumps(dict(version=1, ok=False, error=error)))
    sys.exit(1)


if __name__ == "__main__":
    main()
