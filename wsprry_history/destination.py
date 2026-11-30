"""Station-local destination metadata and protected, immutable enrollment profiles."""

import fcntl
import hashlib
import ipaddress
import json
import os
import re
import secrets
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from . import central, delivery, handoff, install_status, station

TABLES = (
    "CREATE TABLE IF NOT EXISTS route (singleton INTEGER PRIMARY KEY CHECK(singleton=1), pi TEXT, active TEXT, pending TEXT, revision TEXT)",
    "CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY, inputs TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS profiles (pi TEXT, origin TEXT, current TEXT, previous TEXT, PRIMARY KEY(pi,origin))",
    "CREATE TABLE IF NOT EXISTS bindings (fingerprint TEXT PRIMARY KEY, pi TEXT, origin TEXT)",
)


class DestinationError(ValueError):
    """Stable public failure code."""


def origin(value, *, legacy=False):
    if not isinstance(value, str) or len(value) > 512 or not re.fullmatch(r"[!-~]+", value):
        raise DestinationError("invalid_origin")
    try:
        parts = urlsplit(value)
        host = parts.hostname
        if (parts.scheme != "https" or not host or "@" in parts.netloc or "%" in value
                or "?" in value or "#" in value or "\\" in value
                or parts.path not in (("", "/", "/v1/batches") if legacy else ("", "/"))):
            raise ValueError
        match = re.fullmatch(r"(\[[0-9a-fA-F:.]+\]|[A-Za-z0-9.-]+)(?::([0-9]+))?", parts.netloc)
        if not match or parts.port == 0:
            raise ValueError
        port = parts.port
        if match[1].startswith("["):
            host = "[" + ipaddress.IPv6Address(host).compressed + "]"
        elif len(host) > 253 or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", p)
                                        for p in host.split(".")):
            raise ValueError
        return "https://" + host + (f":{port}" if port not in (None, 443) else "")
    except ValueError:
        raise DestinationError("invalid_origin") from None


def digest(data):
    return hashlib.sha256(data).hexdigest()


@contextmanager
def barrier(exclusive=False):
    path = station.CONFIG / "station-delivery.lock"
    if not os.path.lexists(path) and not exclusive and not (station.CONFIG / "station-install.json").exists():
        yield  # Pre-package manual deployment.
        return
    install_status.safe(path)
    with path.open("rb") as fd:
        fcntl.flock(fd, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        yield fd.fileno()


def database():
    return station.CONFIG / "station-destinations.sqlite"


@contextmanager
def connection(write=False):
    path = database()
    exists = os.path.lexists(path)
    if exists:
        install_status.safe(path)
    if not write:
        if not exists:
            yield None
            return
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            db.row_factory = sqlite3.Row
            yield db
        return
    # One admin writer under the install lease. Publish a complete snapshot so a
    # reboot never requires the sandboxed reader to recover a hot SQLite journal.
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".destinations-")
    try:
        with closing(sqlite3.connect(name)) as db:
            db.row_factory = sqlite3.Row
            if exists:
                with connection() as source:
                    source.backup(db)
            with db:
                for sql in TABLES:
                    db.execute(sql)
                yield db
        os.fchown(fd, -1, (station.CONFIG / "station-delivery.lock").stat().st_gid)
        os.fchmod(fd, 0o640)
        os.fsync(fd)
        os.replace(name, path)
        parent = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(parent)
        finally:
            os.close(parent)
    finally:
        os.close(fd)
        Path(name).unlink(missing_ok=True)


def route(db):
    if db is None:
        return None
    row = db.execute("SELECT pi,active,pending,revision FROM route").fetchone()
    return dict(row) if row else None


def current():
    with connection() as db:
        return route(db)


def local_identity():
    if not os.path.lexists(station.CONFIG / "reader.json"):
        return None
    reader = station.config("reader.json")
    handoff.enrolled(reader)
    return reader["pi"]


def preview(db):
    pi = local_identity()
    state = route(db)
    if state:
        if pi != state["pi"]:
            raise DestinationError("identity_changed")
    else:
        active = None
        if os.path.lexists(station.CONFIG / "forwarder.json"):
            config = station.config("forwarder.json")
            if pi and pi != config["pi"]:
                raise DestinationError("identity_changed")
            active = origin(config["endpoint"], legacy=True)
        state = dict(pi=pi, active=active, pending=None, revision="legacy")
    install_status.safe(station.CONFIG / "credentials", directory=True, mode=0o700)
    # Include protected legacy inputs and local grants in the conditional preview.
    # Public callers get only an opaque digest. Runtime status and receipts are excluded.
    names = ["reader.json"]
    if state["revision"] == "legacy":
        names += ["forwarder.json", "collector-ca.pem", "credentials/token", "credentials/token.previous"]
    machine = Path("/etc/machine-id")
    values = [state["revision"], digest(machine.read_bytes()) if machine.exists() else None]
    for name in names:
        path = station.CONFIG / name
        if os.path.lexists(path):
            install_status.safe(path, mode=0o600 if name.startswith("credentials/") else None)
            values.append([name, path.stat().st_ctime_ns, digest(path.read_bytes())])
    return state, digest(handoff.encode(values))


def profile(ref):
    install_status.safe(station.CONFIG / "credentials", directory=True, mode=0o700)
    if not isinstance(ref, str) or not re.fullmatch("[0-9a-f]{64}", ref):
        raise DestinationError("invalid_profile")
    path = station.CONFIG / "credentials" / ("destination-" + ref)
    install_status.safe(path, mode=0o600)
    data = path.read_bytes()
    if digest(data) != ref:
        raise DestinationError("invalid_profile")
    return json.loads(data)


def store_profile(db, pi, target, token, ca):
    from .provision import replace

    if not central.BEARER.fullmatch(token):
        raise DestinationError("invalid_credential")
    install_status.safe(station.CONFIG / "credentials", directory=True, mode=0o700)
    key = digest(token.encode())
    binding = db.execute("SELECT pi,origin FROM bindings WHERE fingerprint=?", (key,)).fetchone()
    if binding and tuple(binding) != (pi, target):
        raise DestinationError("credential_origin_conflict")
    db.execute("INSERT OR IGNORE INTO bindings VALUES(?,?,?)", (key, pi, target))
    data = handoff.encode(dict(pi=pi, origin=target, token=token, ca=ca))
    ref = digest(data)
    replace(station.CONFIG / "credentials", "destination-" + ref, data)
    return ref


def import_legacy(db, state):
    pi, target = state["pi"], state["active"]
    creds = station.CONFIG / "credentials"
    if not target:
        # Leftover unbound legacy secrets are never transferable to a new origin.
        for name in ("token", "token.previous"):
            path = creds / name
            if path.exists():
                token = path.read_text().removesuffix("\n")
                if not central.BEARER.fullmatch(token):
                    raise DestinationError("invalid_credential")
                db.execute("INSERT OR IGNORE INTO bindings VALUES(?,?,?)", (digest(token.encode()), pi, ""))
        return
    config = station.config("forwarder.json")
    ca_path = config["ca"]
    if ca_path not in (None, str(station.CONFIG / "collector-ca.pem")):
        raise DestinationError("invalid_configuration")
    ca = Path(ca_path).read_text() if ca_path and Path(ca_path).exists() else None
    refs = []
    for name in ("token", "token.previous"):
        path = creds / name
        ref = None
        if path.exists():
            token = path.read_text().removesuffix("\n")
            ref = store_profile(db, pi, target, token, ca)
        refs.append(ref)
    if refs[0] and (not ca_path or ca):
        db.execute("INSERT INTO profiles VALUES(?,?,?,?)", (pi, target, *refs))


def check_preview(state, observed, pi, expected):
    if not state["pi"] or pi != state["pi"]:
        raise DestinationError("identity_mismatch")
    if expected != observed:
        raise DestinationError("stale_revision")


def save_route(db, pi, active, pending):
    db.execute("INSERT OR REPLACE INTO route VALUES(1,?,?,?,?)", (pi, active, pending, secrets.token_hex(16)))


def request(pi, revision, target, request_id):
    target = origin(target)
    if not re.fullmatch("[0-9a-f]{32}", request_id):
        raise DestinationError("invalid_request_id")
    inputs = digest(handoff.encode([pi, revision, target]))
    with barrier(True), connection(True) as db:
        state, observed = preview(db)
        if not pi or state["pi"] != pi:
            raise DestinationError("identity_mismatch")
        used = db.execute("SELECT inputs FROM requests WHERE id=?", (request_id,)).fetchone()
        if used:
            if used[0] != inputs:
                raise DestinationError("request_id_conflict")
            return False
        check_preview(state, observed, pi, revision)
        if state["revision"] == "legacy":
            import_legacy(db, state)
        known = db.execute("SELECT current FROM profiles WHERE pi=? AND origin=?", (pi, target)).fetchone()
        if known:
            profile(known[0])
        save_route(db, pi, target if known else state["active"], None if known else target)
        db.execute("INSERT INTO requests VALUES(?,?)", (request_id, inputs))
    return True


def bundle(state):
    if not state:
        c = station.forward_config()
        token = (station.CONFIG / "credentials/token").read_text().strip()
        return dict(pi=c["pi"], origin=origin(c["endpoint"], legacy=True), ca=Path(c["ca"]).read_text() if c["ca"] else None,
                    token=token, revision=None)
    if state["pi"] != local_identity():
        raise DestinationError("identity_changed")
    if state["pending"]:
        return dict(pi=state["pi"], origin=None, revision=state["revision"])
    with connection() as db:
        row = db.execute("SELECT current FROM profiles WHERE pi=? AND origin=?", (state["pi"], state["active"])).fetchone()
    if not row:
        raise DestinationError("invalid_profile")
    value = profile(row[0])
    if (value["pi"], value["origin"]) != (state["pi"], state["active"]):
        raise DestinationError("invalid_profile")
    return dict(value, revision=state["revision"])


def provision(action, pi, revision, target, token=None, private_ca=False):
    target = origin(target)
    with barrier(True), connection(True) as db:
        state, observed = preview(db)
        check_preview(state, observed, pi, revision)
        if state["revision"] == "legacy" or target != (state["pending"] or state["active"]):
            raise DestinationError("destination_mismatch")
        row = db.execute("SELECT current,previous FROM profiles WHERE pi=? AND origin=?", (pi, target)).fetchone()
        old, previous = tuple(row) if row else (None, None)
        if action == "confirm":
            if state["pending"] or not old:
                raise DestinationError("enrollment_pending")
            db.execute("UPDATE profiles SET previous=NULL WHERE pi=? AND origin=?", (pi, target))
        else:
            if action == "rollback":
                if state["pending"] or not previous:
                    raise DestinationError("no_rollback")
                data = profile(previous)
                token, ca = data["token"], data["ca"]
            elif private_ca:
                path = station.CONFIG / ("destination-ca-" + revision + ".pem")
                install_status.safe(path)
                ca = path.read_text()
            else:
                ca = profile(old)["ca"] if old else None
            with closing(delivery.endpoint(target, cadata=ca)) as conn:
                conn.connect()
            ref = store_profile(db, pi, target, token, ca)
            if action == "rollback":
                previous = None
            elif old and old != ref:
                if previous:
                    raise DestinationError("confirm_rotation_first")
                previous = old
            db.execute("INSERT OR REPLACE INTO profiles VALUES(?,?,?,?)", (pi, target, ref, previous))
        save_route(db, pi, target, None)
    # Remove retired managed credential material after the new state is durable.
    # A retry also cleans up profiles staged by an interrupted earlier write.
    with connection() as db:
        retained = {ref for row in db.execute("SELECT current,previous FROM profiles") for ref in row if ref}
    for path in (station.CONFIG / "credentials").glob("destination-*"):
        ref = path.name.removeprefix("destination-")
        if re.fullmatch("[0-9a-f]{64}", ref) and ref not in retained:
            install_status.safe(path, mode=0o600)
            path.unlink()
