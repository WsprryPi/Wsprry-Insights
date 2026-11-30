"""Install one verified role archive on a dedicated systemd host."""

import argparse
import fcntl
import grp
import hashlib
import json
import os
import pwd
import re
import secrets
import shutil
import ssl
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
META = json.loads((ROOT / "manifest.json").read_text())
ROLE = META["role"]
ETC = Path("/etc/wsprry-history")
CREDS = ETC / "credentials"
UNITS = Path("/etc/systemd/system")
LIVE = Path("/opt/wsprry-history")
RELEASES = Path("/opt/wsprry-history-releases")
RECORD = ETC / (ROLE + "-install.json")
PENDING = ETC / (ROLE + "-pending.json")
# Exact service files from the documented pre-package installation.
MANUAL = {
    "wsprry-history-reader.service": "8783993ab8c4377109d328070c95f6fbd3d71e8ad0c2b67b24f83447021ff875",
    "wsprry-history-forwarder.service": "5acb7f865e53b4bd9bb7dc94104769d4cda58a007983260c6cade8369d06dc20",
    "wsprry-history-ingest.service": "9e45af5043df930a805f387336b53202ce2b5c684b49953229f8395c3feb8964",
}


def run(*argv, capture=False, **kwargs):
    result = subprocess.run(argv, check=True, text=True, stdout=subprocess.PIPE if capture else None, **kwargs)
    return result.stdout.strip() if capture else None


def ctl(*args, **opts):
    return run("systemctl", *args, **opts)


def prop(unit, name):
    result = subprocess.run(["systemctl", "show", "--value", "-p", name, unit], text=True, capture_output=True)
    if result.returncode not in (0, 4):
        raise ValueError(f"cannot inspect {unit} {name}: {result.stderr.strip()}")
    return result.stdout.strip()


def verify(path, directory=False, mode=None):
    st = path.lstat()
    if (not (stat.S_ISDIR if directory else stat.S_ISREG)(st.st_mode)
            or st.st_uid != 0 or st.st_mode & 0o022 or mode is not None and stat.S_IMODE(st.st_mode) != mode):
        raise ValueError(f"unsafe ownership, type, or permissions: {path}")


def mkdir(path, mode=0o755):
    path.mkdir(mode=mode, exist_ok=True)
    verify(path, directory=True, mode=mode if mode == 0o700 else None)


def atomic(path, data, mode=0o644):
    if os.path.lexists(path):
        verify(path)
        if path.read_bytes() == data and stat.S_IMODE(path.stat().st_mode) == mode:
            return
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            os.fchmod(out.fileno(), mode)
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, path)
        directory = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        Path(name).unlink(missing_ok=True)


def metadata(path):
    if not os.path.lexists(path):
        return {}
    verify(path)
    return json.loads(path.read_bytes())


def account(name):
    try:
        user = pwd.getpwnam(name)
    except KeyError:
        return False
    group = grp.getgrnam(name)
    if (user.pw_uid == 0 or group.gr_gid == 0 or user.pw_gid != group.gr_gid or
            user.pw_shell not in ("/sbin/nologin", "/usr/sbin/nologin") or group.gr_mem or
            set(os.getgrouplist(name, user.pw_gid)) != {user.pw_gid} or
            [u.pw_name for u in pwd.getpwall() if u.pw_gid == group.gr_gid or u.pw_uid == user.pw_uid] != [name] or
            [g.gr_name for g in grp.getgrall() if g.gr_gid == group.gr_gid] != [name] or
            not any(row.startswith(name + ":") for row in Path("/etc/passwd").read_text().splitlines()) or
            not any(row.startswith(name + ":") for row in Path("/etc/group").read_text().splitlines())):
        raise ValueError(f"conflicting service account {name}")
    return True


def identities(runtime):
    if ROLE == "station":
        names = ("reader", "forwarder", "observe", "handoff")
        present = set()
        for name in names:
            full = "wsprry-history-" + name
            for lookup in (pwd.getpwnam, grp.getgrnam):
                try:
                    lookup(full)
                    present.add(name)
                except KeyError:
                    pass
        if not present:
            run("systemd-sysusers", ASSETS / "wsprry-history.sysusers")
        # Refuse partial pre-existing account sets before adding memberships.
        for name in names[:2]:
            user = "wsprry-history-" + name
            run("runuser", "-u", user, "--", runtime / "bin/python", "-I", "-c",
                "from wsprry_history.station import accounts; accounts(" + repr(user) + ")")
    else:
        for name in ("wsprry-history-ingest", "wsprry-history-poll"):
            if not account(name):
                try:
                    grp.getgrnam(name)
                except KeyError:
                    pass
                else:
                    raise ValueError(f"pre-existing service group {name}")
                run("useradd", "--system", "--user-group", "--no-create-home", "--home-dir", "/nonexistent",
                    "--shell", "/usr/sbin/nologin", name)
                account(name)


def stage(args):
    mkdir(RELEASES)
    runtime = RELEASES / (ROLE + "-" + META["commit"])
    if runtime.exists():
        verify(runtime, directory=True)
    if not (runtime / ".complete").is_file():
        runtime.mkdir(mode=0o755, exist_ok=True)
        run(sys.executable, "-m", "venv", runtime)
        spec = str(ROOT / "source") + ("[server]" if ROLE == "collector" else "")
        options = ["--no-index", "--find-links", str(args.wheelhouse)] if args.wheelhouse else []
        run(runtime / "bin/pip", "install", "--disable-pip-version-check", *options, spec)
        run(runtime / "bin/pip", "check")
        if ROLE == "collector":
            shutil.copytree(ASSETS, runtime / "assets", dirs_exist_ok=True)
        atomic(runtime / ".complete", META["commit"].encode())
    return runtime


def switch(runtime):
    if LIVE.is_symlink():
        if LIVE.resolve().parent != RELEASES:
            raise ValueError(f"unexpected runtime target {LIVE}")
    elif os.path.lexists(LIVE):
        verify(LIVE, directory=True)
        if not (LIVE / "pyvenv.cfg").is_file() or not (LIVE / "bin/python").exists():
            raise ValueError(f"unrecognized manual runtime {LIVE}")
        LIVE.rename(RELEASES / "manual-venv")
    with tempfile.TemporaryDirectory(dir=LIVE.parent) as tmp:
        link = Path(tmp) / "runtime"
        link.symlink_to(runtime)
        os.replace(link, LIVE)


def db_command(args, runtime, action, *extra):
    # Clear inherited libpq overrides, service files, and password authentication settings.
    env = dict(PATH="/usr/sbin:/usr/bin:/sbin:/bin", PGDATABASE=args.database, PGHOST="/var/run/postgresql",
               PGPORT="5432", PGREQUIREAUTH="none", PGCONNECT_TIMEOUT="5")
    return run("runuser", "-u", args.owner, "--", runtime / "bin/python", "-I", "-m", "wsprry_history.install_db",
               action, runtime / "assets", *extra, capture=True, env=env, cwd="/")


def tls_inputs(args):
    for attr in ("chain", "key"):
        source = getattr(args, attr)
        verify(source, mode=0o600 if attr == "key" else None)
        with os.fdopen(os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
            st = os.fstat(stream.fileno())
            if (not stat.S_ISREG(st.st_mode) or st.st_uid or st.st_mode & (0o077 if attr == "key" else 0o022)
                    or st.st_size > 1024 * 1024):
                raise ValueError(f"unsafe TLS {attr}")
            target = ROOT / ("tls-" + attr)
            atomic(target, stream.read(1024 * 1024 + 1), 0o600)
            setattr(args, attr, target)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]*", args.hostname):
        raise ValueError("expected a certificate DNS hostname")
    ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(args.chain, args.key, password=lambda: "")
    result = run("openssl", "x509", "-in", args.chain, "-noout", "-checkhost", args.hostname, capture=True)
    if not result.endswith(" does match certificate"):
        raise ValueError("certificate does not cover selected hostname")
    start = run("openssl", "x509", "-in", args.chain, "-noout", "-startdate", capture=True)
    if ssl.cert_time_to_seconds(start.removeprefix("notBefore=")) > time.time():
        raise ValueError("certificate is not yet valid")
    run("openssl", "x509", "-in", args.chain, "-noout", "-checkend", "0")
    for dest, src, mode in ((ETC/"server-chain.pem",args.chain,None),(CREDS/"server-key",args.key,0o600)):
        if os.path.lexists(dest):
            verify(dest, mode=mode)
            if dest.read_bytes() != src.read_bytes():
                raise ValueError(f"installed TLS material differs: review certificate rotation at {dest}")


def overrides(unit, guard, database=None):
    """Keep independent resource limits. Treat settings affecting execution or authority as conflicts."""
    selected = False
    for name in prop(unit, "DropInPaths").split():
        path = Path(name)
        if path == guard:
            continue
        verify(path)
        section = ""
        for raw in path.read_text().splitlines():
            line = raw.strip()
            if not line or line.startswith(("#", ";")):
                continue
            if line.startswith("[") and line.endswith("]"):
                section = line
                continue
            key, sep, value = line.partition("=")
            if sep and not line.endswith(chr(92)):
                if section == "[Unit]" and key in ("Description", "Documentation"):
                    continue
                if section == "[Service]" and key in ("CPUWeight", "IOWeight", "MemoryHigh", "MemoryMax"):
                    continue
                if section == "[Service]" and database and key == "Environment" and value == "PGDATABASE=" + database:
                    selected = True
                    continue
            raise ValueError(f"review conflicting drop-in {path} on {unit}")
    return selected


FORWARDER = "wsprry-history-forwarder.service"
READER = "wsprry-history-reader.service"


def station_plan(choice, saved, journal):
    """Capture both operator intent and live state before stopping workers."""
    previous = journal.get("station_plan")
    if previous is not None:
        if choice and previous["enabled"] != (choice == "on"):
            raise ValueError("retry the interrupted upgrade with its original forwarding choice")
        return previous
    if choice:
        enabled = choice == "on"
        return dict(enabled=enabled, boot=enabled, start=[READER, FORWARDER] if enabled else [])
    if journal:
        raise ValueError("retry the older interrupted installer with an explicit --forwarding on or off")
    marker = ETC / "forwarding.enabled"
    enabled = os.path.lexists(marker)
    if enabled:
        verify(marker)
    boot_state = prop(FORWARDER, "UnitFileState")
    active = [unit for unit in (READER, FORWARDER)
              if prop(unit, "ActiveState") in ("active", "activating", "reloading")]
    if saved:
        if boot_state not in ("enabled", "disabled"):
            raise ValueError("review the station forwarder boot state before upgrading")
    elif os.path.lexists(LIVE) or any(os.path.lexists(UNITS / unit) for unit in (READER, FORWARDER)) or enabled or (
            ETC.exists() and any(ETC.iterdir())):
        # A complete manual installation carries its persistent choice in systemd.
        # A disabled but running service has no single saved forwarding choice.
        if (not all((UNITS / unit).is_file() for unit in (READER, FORWARDER))
                or boot_state not in ("enabled", "disabled") or (boot_state == "disabled" and (active or enabled))):
            raise ValueError("manual forwarding choice is ambiguous; specify --forwarding on or off")
        enabled = enabled or boot_state == "enabled"
    elif boot_state or active:
        raise ValueError("review the unmanaged station units and specify --forwarding on or off")
    return dict(enabled=enabled, boot=boot_state == "enabled", start=active if enabled else [])


def install(args):
    if os.path.lexists(ETC):
        verify(ETC, directory=True)
    if (ETC / ("collector-install.json" if ROLE == "station" else "station-install.json")).exists():
        raise ValueError("use separate collector and station hosts for packaged roles")
    saved = metadata(RECORD)
    journal = metadata(PENDING)
    plan = station_plan(args.forwarding, saved, journal) if ROLE == "station" else None
    mkdir(ETC)
    mkdir(CREDS, 0o700)
    if LIVE.is_symlink():
        if LIVE.resolve().parent != RELEASES:
            raise ValueError(f"unexpected runtime target {LIVE}")
    elif os.path.lexists(LIVE):
        verify(LIVE, directory=True)
        if not (LIVE / "pyvenv.cfg").is_file() or not (LIVE / "bin/python").exists() or (RELEASES/"manual-venv").exists():
            raise ValueError("unrecognized manual runtime or occupied backup path")
    services = {}
    runtime = stage(args)
    if ROLE == "collector":
        if not args.database.isprintable() or not 1 <= len(args.database.encode()) <= 63:
            raise ValueError("expected a printable PostgreSQL database name of at most 63 bytes")
        if any(state.get("database", args.database) != args.database for state in (saved, journal)):
            raise ValueError("database conflicts with the prior installation")
        tls_inputs(args)
        if os.path.lexists(CREDS/"fence"):
            verify(CREDS/"fence", mode=0o600)
        fresh = db_command(args, runtime, "prepare") == "fresh"
        if fresh and args.activate_fresh and (CREDS/"fence").exists() and not journal.get("fresh_setup"):
            raise ValueError("fresh database already has a host fence; review its authority before setup")
        print(f"Installing collector for {args.hostname}, local database {args.database}", flush=True)
    ctl("daemon-reload")
    for src in sorted(ASSETS.glob("*.service")):
        dest = UNITS / src.name
        guard = dest.with_name(dest.name+".d") / "00-insights-upgrade.conf"
        selected = overrides(src.name, guard, getattr(args, "database", None))
        data = src.read_bytes()
        if ROLE == "collector":
            data = data.replace(b"Environment=PGDATABASE=wsprry_history\n", b"")
            name = args.database.replace(chr(92), chr(92)*2).replace('"', chr(92)+'"').replace("%", "%%")
            data = data.replace(b"[Service]\n", ('[Service]\nEnvironment="PGDATABASE=' + name + '"'
                                " PGHOST=/var/run/postgresql PGPORT=5432\n").encode())
        digest = hashlib.sha256(data).hexdigest()
        if os.path.lexists(dest):
            verify(dest)
            known = {digest, MANUAL.get(src.name), saved.get("units", {}).get(src.name),
                     journal.get("units", {}).get(src.name)}
            if hashlib.sha256(dest.read_bytes()).hexdigest() not in known:
                raise ValueError(f"administrator-owned service conflict: {dest}")
            if (not saved and not journal and src.name.endswith("-ingest.service") and
                    args.database != "wsprry_history" and not selected and dest.read_bytes() != data):
                raise ValueError("manual ingestion unit selects another database")
        elif prop(src.name, "FragmentPath"):
            raise ValueError(f"unmanaged service location: {src.name}")
        services[src.name] = data
    identities(runtime)
    if ROLE == "station":
        run(runtime / "bin/python", "-I", "-m", "wsprry_history.install_status")
        spool = Path("/var/lib/wsprry-history-forwarder")
        if os.path.lexists(spool):
            user = pwd.getpwnam("wsprry-history-forwarder")
            st = spool.lstat()
            if not stat.S_ISDIR(st.st_mode) or (st.st_uid, st.st_gid, stat.S_IMODE(st.st_mode)) != (user.pw_uid, user.pw_gid, 0o700):
                raise ValueError(f"unsafe station state directory {spool}")
            for filename in ("queue.sqlite", "queue.sqlite-journal", "queue.sqlite-shm", "queue.sqlite-wal", "forwarder.lock"):
                path = spool / filename
                if os.path.lexists(path):
                    st = path.lstat()
                    if not stat.S_ISREG(st.st_mode) or st.st_uid != user.pw_uid or st.st_mode & 0o077 or st.st_nlink != 1:
                        raise ValueError(f"unsafe station state file {path}")
    live = [n for n in services if prop(n, "ActiveState") in ("active", "activating", "reloading")]
    if not journal:
        journal = {"active": live, "units": {}, "database": getattr(args, "database", None),
                   "new_ingest": not (UNITS/"wsprry-history-ingest.service").exists()}
    if ROLE == "collector":
        journal["fresh_setup"] = bool(journal.get("fresh_setup") or (fresh and args.activate_fresh))
    if plan is not None:
        journal["station_plan"] = plan
    journal["units"].update({n: hashlib.sha256(data).hexdigest() for n, data in services.items()})
    atomic(PENDING, json.dumps(journal).encode(), 0o600)
    for unit in services:
        guarddir = UNITS / (unit+".d")
        mkdir(guarddir)
        guard = guarddir / "00-insights-upgrade.conf"
        content = f"[Unit]\nConditionPathExists=!{PENDING.with_suffix('.hold')}\n".encode()
        if os.path.lexists(guard) and guard.read_bytes() != content:
            raise ValueError(f"upgrade guard conflict: {guard}")
        atomic(guard, content)
    hold = PENDING.with_suffix(".hold")
    atomic(hold, b"")
    ctl("daemon-reload")
    for unit in services:
        if prop(unit, "LoadState") != "not-found":
            ctl("stop", unit)
    starts = set(journal["active"])
    if ROLE == "collector":
        fence = CREDS / "fence"
        activate = args.activate_fresh and fresh
        if activate and not fence.exists():
            atomic(fence, (secrets.token_hex(32)+"\n").encode(), 0o600)
        value = fence.read_text().strip() if fence.exists() else ""
        file_hash = hashlib.sha256(value.encode()).hexdigest() if re.fullmatch("[0-9a-f]{64}", value) else ""
        if activate and not file_hash:
            raise ValueError("invalid fresh fence source")
        admission = db_command(args, runtime, "apply", "--file-digest", file_hash,
                               *(["--fresh-digest", file_hash] if activate else []))
        for service_user in ("wsprry-history-ingest", "wsprry-history-poll"):
            peer = run("runuser", "-u", service_user, "--", "psql", "-XAtw", "-h", "/var/run/postgresql",
                       "-p", "5432", "-c", "SELECT system_user", capture=True,
                       env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "PGDATABASE": args.database}, cwd="/")
            if peer != "peer:" + service_user:
                raise ValueError(f"local peer authentication required for {service_user}")
        atomic(ETC/"server-chain.pem", args.chain.read_bytes())
        atomic(CREDS/"server-key", args.key.read_bytes(), 0o600)
        dashboard = Path("/usr/share/wsprry-history")
        mkdir(dashboard)
        mkdir(dashboard/"grafana")
        for source in (ASSETS/"grafana").glob("*.json"):
            atomic(dashboard/"grafana"/source.name, source.read_bytes())
        ingest = "wsprry-history-ingest.service"
        if journal["new_ingest"] and admission == "open":
            starts.add(ingest)
        if admission != "open":
            starts.discard(ingest)
            print(f"Admission {admission}; review the fence and the documented recovery procedure.")
    switch(runtime)
    for name, data in services.items():
        atomic(UNITS/name, data)
    ctl("daemon-reload")
    for name in services:
        dest = UNITS / name
        if prop(name, "FragmentPath") != str(dest):
            raise ValueError(f"unexpected loaded service path for {name}")
        overrides(name, UNITS / (name + ".d") / "00-insights-upgrade.conf", getattr(args, "database", None))
    if ROLE == "collector" and journal["new_ingest"] and admission == "open":
        ctl("enable", ingest)
    hold.unlink()
    try:
        if ROLE == "station":
            run(runtime / "bin/python", "-I", "-c",
                "import json, sys; from wsprry_history.station_control import apply; apply(**json.loads(sys.argv[1]))",
                json.dumps(plan))
        else:
            for name in sorted(starts):
                ctl("start", name)
        if ROLE == "station":
            run(runtime/"bin/python", "-I", "-m", "wsprry_history.install_status")
        atomic(RECORD, json.dumps(dict(META, units=journal["units"], database=journal["database"])).encode())
        PENDING.unlink()
    except BaseException:
        atomic(hold, b"")
        for unit in services:
            ctl("stop", unit)
        raise
    print(f"Installed {ROLE} {META['version']} ({META['commit']})")


cli = argparse.ArgumentParser(description=__doc__)
cli.add_argument("--wheelhouse", type=Path, help="local build and runtime wheels")
if ROLE == "collector":
    for name in ("database", "owner", "hostname"):
        cli.add_argument("--"+name, required=True)
    for name in ("chain", "key"):
        cli.add_argument("--"+name, type=Path, required=True)
    cli.add_argument("--activate-fresh", action="store_true")
else:
    cli.add_argument("--forwarding", choices=("on", "off"))
args = cli.parse_args()
os.umask(0o022)
with open("/run/wsprry-history-install.lock", "a") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    try:
        install(args)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        if PENDING.exists():
            print(f"Last recorded installation: {metadata(RECORD).get('commit', 'manual or fresh')}; "
                  f"candidate: {META['commit']}", file=sys.stderr)
            if ROLE == "collector":
                subprocess.run(["runuser", "-u", args.owner, "--", "psql", "-XAtw", "-h", "/var/run/postgresql",
                                "-p", "5432", "-c",
                                "SELECT 'Installed schema '||max(version) FROM wsprry_history.schema_version"],
                               cwd="/", env={"PATH":"/usr/sbin:/usr/bin:/sbin:/bin", "PGDATABASE":args.database})
        sys.exit(f"{ROLE} {META['version']} ({META['commit']}) installation incomplete: {exc}. "
                 "Review the selected schema and installed runtime, then rerun the compatible artifact with the same inputs.")
