"""Local administrator interface to the installed Insights station workers."""

import argparse
import fcntl
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

from . import destination, install_status, station
from .unit_policy import review_dropin

READER = station.READER + ".service"
FORWARDER = station.FORWARDER + ".service"
UNITS = (READER, FORWARDER)
LOCK = Path("/run/wsprry-history-install.lock")
RELEASE = Path(sys.prefix).resolve()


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
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        try:
            os.fchmod(fd, 0o644)
            os.fsync(fd)
        finally:
            os.close(fd)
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
        managed = destination.current()
        if managed and managed["pending"]:
            return "pending", ["destination_credential"], None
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
    try:
        result = subprocess.run(
            ["/usr/sbin/runuser", "-u", station.FORWARDER, "--", sys.executable, "-I", "-m",
             "wsprry_history.install_status", "--last-acceptance"],
            capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    stamp = result.stdout.strip().removeprefix("last durable central acceptance (Unix UTC): ")
    return int(stamp) if not result.returncode and stamp.isascii() and stamp.isdecimal() else None


def snapshot(*, include_acceptance=True):
    state, missing, invalid = enrollment()
    reader, forwarder = (properties(unit) for unit in UNITS)
    return dict(forwarding=marker(), enrollment=state, missing=missing, invalid_input=invalid,
                reader=reader["ActiveState"], forwarder=forwarder["ActiveState"],
                forwarder_boot=forwarder["UnitFileState"], producer="unknown",
                last_acceptance_unix=last_acceptance() if include_acceptance and state == "ready" else None)


def apply(enabled, boot, start, *, release_install_hold=False):
    """Run with the shared installation lock held. start is the set of workers to restore."""
    state, _, _ = enrollment()
    if enabled and state == "invalid":
        raise ControlError("invalid_configuration")
    for unit in UNITS:
        properties(unit)
    save_choice(enabled)
    capture = state == "ready" or (state == "pending" and bool(destination.current()))
    if not enabled or not capture:
        systemctl("stop", FORWARDER, READER)
    action = "enable" if boot else "disable"
    if properties(FORWARDER)["UnitFileState"] != ("enabled" if boot else "disabled"):
        systemctl(action, FORWARDER)
    if release_install_hold:
        # A reboot before this point must leave all candidate units held.
        (station.CONFIG / "station-pending.hold").unlink()
    if enabled and capture and start:
        systemctl("start", *start)
        if FORWARDER in start and READER not in start:
            systemctl("stop", READER)
    result = snapshot()
    if result["forwarding"] != enabled or result["forwarder_boot"] != ("enabled" if boot else "disabled"):
        raise ControlError("incomplete_transition")
    expected = set(start) if enabled and capture else set()
    for unit, field in ((READER, "reader"), (FORWARDER, "forwarder")):
        if result[field] != ("active" if unit in expected else "inactive"):
            raise ControlError("incomplete_transition")
    return result


@contextmanager
def lease(mutate):
    # After a reboot the volatile lock may not exist yet. A status read creates nothing.
    if not mutate and not LOCK.exists():
        yield False
        return
    flags = os.O_RDWR | os.O_CREAT if mutate else os.O_RDONLY
    with os.fdopen(os.open(LOCK, flags | os.O_NOFOLLOW, 0o600), "r") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX if mutate else fcntl.LOCK_SH)
        yield True


def verify_activation_units(metadata):
    """Only start the installed service definitions and their accepted overrides."""
    directory = Path("/etc/systemd/system")
    for name in (*UNITS, "wsprry-history-provisioned.service"):
        path = directory / name
        install_status.safe(path)
        if hashlib.sha256(path.read_bytes()).hexdigest() != metadata["units"].get(name):
            raise ControlError("unit_conflict")
        values = systemctl("show", "-p", "FragmentPath", "-p", "NeedDaemonReload", "-p", "DropInPaths", name)
        fields = dict(line.split("=", 1) for line in values.splitlines())
        if fields.get("FragmentPath") != str(path) or fields.get("NeedDaemonReload") != "no":
            raise ControlError("unit_conflict")
        guard = directory / (name + ".d") / "00-insights-upgrade.conf"
        paths = [Path(value) for value in fields.get("DropInPaths", "").split()]
        if guard not in paths:
            raise ControlError("unit_conflict")
        for drop in paths:
            install_status.safe(drop)
            if drop == guard:
                if drop.read_text() != "[Unit]\nConditionPathExists=!/etc/wsprry-history/station-pending.hold\n":
                    raise ControlError("unit_conflict")
            else:
                try:
                    review_dropin(drop)
                except ValueError as exc:
                    raise ControlError("unit_conflict") from exc


def installed():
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
    metadata = json.loads(record.read_bytes())
    if (not isinstance(metadata, dict) or metadata.get("role") != "station"
            or not isinstance(metadata.get("units"), dict)):
        raise ControlError("invalid_installation")
    if Path("/opt/wsprry-history").resolve() != RELEASE:
        raise ControlError("runtime_changed")
    return metadata


def destination_status():
    with destination.connection() as db:
        state, revision = destination.preview(db)
    local = snapshot(include_acceptance=False)
    details = {}
    if station.STATE.exists():
        cmd = ["/usr/sbin/runuser", "-u", station.FORWARDER, "--", sys.executable, "-I",
               "-m", "wsprry_history.install_status", "--delivery-details"]
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
            if result.returncode == 0:
                details = json.loads(result.stdout) or {}
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
    permitted = bool(local["forwarding"] and state["active"] and not state["pending"] and local["enrollment"] == "ready")
    expected = None if state["revision"] == "legacy" else state["revision"]
    remote = details.get("remote") if details.get("remote_revision") == expected else None
    return dict(pi=state["pi"], active=state["active"], pending=state["pending"], revision=revision,
                enrollment=local["enrollment"], missing=local["missing"], forwarding=local["forwarding"],
                forwarder=local["forwarder"], upload_permitted=permitted, remote=remote,
                last_acceptance_unix=details.get("time"), last_acceptance_origin=details.get("origin"))


def reconcile_destination():
    if marker():
        systemctl("restart", FORWARDER)


def execute(operation, *args):
    if os.geteuid():
        raise ControlError("permission_denied")
    read = operation in ("status", "destination")
    with lease(not read) as locked:
        metadata = installed()
        if read:
            result = destination_status() if operation == "destination" else snapshot()
            if not locked and LOCK.exists():
                return execute(operation)
            return result
        if operation in ("request-destination", "enable-destination"):
            verify_activation_units(metadata)
            if operation == "request-destination":
                changed = destination.request(*args)
                if changed or properties(FORWARDER)["ActiveState"] == "inactive":
                    reconcile_destination()
            else:
                pi, revision, target = args
                with destination.connection() as db:
                    state, observed = destination.preview(db)
                destination.check_preview(state, observed, pi, revision)
                if destination.origin(target) != (state["pending"] or state["active"]):
                    raise ControlError("destination_mismatch")
                apply(True, True, UNITS)
            return destination_status()
        if operation not in ("enable", "disable"):
            raise ControlError("invalid_operation")
        enabled = operation == "enable"
        if enabled:
            verify_activation_units(metadata)
        return apply(enabled, enabled, UNITS if enabled else ())


class PublicParser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, '{"version":1,"ok":false,"error":"invalid_usage"}\n')


def main():
    parser = PublicParser(description=__doc__)
    subs = parser.add_subparsers(dest="operation", required=True)
    for name in ("status", "enable", "disable", "destination", "request-destination", "enable-destination"):
        sub = subs.add_parser(name)
        if name in ("request-destination", "enable-destination"):
            for arg in ("pi", "revision", "origin"):
                sub.add_argument(arg)
        if name == "request-destination":
            sub.add_argument("request_id")
    args = parser.parse_args()
    try:
        result = execute(args.operation, *(v for k, v in vars(args).items() if k != "operation"))
    except (ControlError, destination.DestinationError) as exc:
        error = str(exc)
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error, subprocess.SubprocessError):
        error = "unavailable"
    else:
        print(json.dumps(dict(version=1, ok=True, **result)))
        return
    print(json.dumps(dict(version=1, ok=False, error=error)))
    sys.exit(1)


if __name__ == "__main__":
    main()
