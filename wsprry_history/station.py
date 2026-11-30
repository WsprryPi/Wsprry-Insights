"""Linux reader and forwarder service entry points. Local configuration is administrator-owned."""

import argparse
import fcntl
import grp
import json
import os
import pwd
import random
import socket
import stat
import struct
import subprocess
import sys
import threading
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

from . import delivery
from . import handoff as wire
from . import observation as obs
from .spool import Spool

READER = "wsprry-history-reader"
FORWARDER = "wsprry-history-forwarder"
OBSERVER = "wsprry-history-observe"
CLIENTS = "wsprry-history-handoff"
DIRECTORY = Path("/run/wsprry-history-reader")
CONFIG = Path("/etc/wsprry-history")
STATE = Path("/var/lib/wsprry-history-forwarder")


def config(name):
    path = CONFIG / name
    for ancestor in (Path("/"), Path("/etc"), CONFIG):
        st = ancestor.lstat()
        wire.check(
            st.st_uid == 0 and stat.S_ISDIR(st.st_mode) and not st.st_mode & 0o022
        )
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as f:
        st = os.fstat(f.fileno())
        wire.check(
            st.st_uid == 0
            and stat.S_ISREG(st.st_mode)
            and not st.st_mode & 0o022
            and st.st_size <= 16384
        )
        return obs.load(f.read(16385))


def local_accounts(name, columns):
    path = Path("/etc") / name
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as f:
        st = os.fstat(f.fileno())
        wire.check(
            st.st_uid == 0 and stat.S_ISREG(st.st_mode) and not st.st_mode & 0o022
        )
        data = f.read(1024 * 1024 + 1)
    wire.check(len(data) <= 1024 * 1024 and data.endswith(b"\n"))
    rows = [
        line.split(":")
        for line in data.decode().splitlines()
        if line and not line.startswith("#")
    ]
    wire.check(len(rows) <= 4096 and all(len(line) == columns for line in rows))
    return rows


def accounts(role):
    users = [pwd.getpwnam(n) for n in (READER, FORWARDER)]
    private, forward, observe, clients = [
        grp.getgrnam(n).gr_gid for n in (READER, FORWARDER, OBSERVER, CLIENTS)
    ]
    wire.check(len({private, forward, observe, clients, 0}) == 5)
    wire.check(users[0].pw_gid == private and users[1].pw_gid == forward)
    wire.check(len({users[0].pw_uid, users[1].pw_uid, 0}) == 3)
    passwd = local_accounts("passwd", 7)
    groups = local_accounts("group", 4)
    for name, gid in zip(
        (READER, FORWARDER, OBSERVER, CLIENTS), (private, forward, observe, clients)
    ):
        local = [r for r in groups if r[0] == name or r[2] == str(gid)]
        wire.check(len(local) == 1 and local[0][0] == name and local[0][2] == str(gid))
    for user in users:
        wire.check(not grp.getgrgid(user.pw_gid).gr_mem)
        wire.check([p.pw_name for p in pwd.getpwall() if p.pw_gid == user.pw_gid] == [user.pw_name])
    for group, gid, member in (
        (OBSERVER, observe, READER),
        (CLIENTS, clients, FORWARDER),
    ):
        members = grp.getgrnam(group).gr_mem
        wire.check(
            members == [member] and not any(row[3] == str(gid) for row in passwd)
        )
    for u, extra in zip(users, (observe, clients)):
        local = [r for r in passwd if r[0] == u.pw_name or r[2] == str(u.pw_uid)]
        wire.check(
            len(local) == 1
            and local[0][0] == u.pw_name
            and local[0][2:4] == [str(u.pw_uid), str(u.pw_gid)]
            and local[0][6] == u.pw_shell
        )

        wire.check(
            u.pw_shell in ("/usr/sbin/nologin", "/sbin/nologin")
            and set(os.getgrouplist(u.pw_name, u.pw_gid)) == {u.pw_gid, extra}
        )
        wire.check(sum(a.pw_uid == u.pw_uid for a in pwd.getpwall()) == 1)
    u = users[0 if role == READER else 1]
    allowed = {private, observe, clients} if role == READER else {forward, clients}
    wire.check(os.geteuid() == u.pw_uid and {os.getegid(), *os.getgroups()} <= allowed)
    return users[0].pw_uid, users[1].pw_uid, clients


@contextmanager
def handoff_dir(uid, gid):
    with ExitStack() as opened:
        fd = None
        for name in DIRECTORY.parts:
            fd = os.open(name, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
            opened.callback(os.close, fd)
            st = os.fstat(fd)
            if name == DIRECTORY.name:
                wire.check(
                    (st.st_uid, st.st_gid, stat.S_IMODE(st.st_mode))
                    == (uid, gid, 0o750)
                )
            else:
                obs.verify_inode(st, None, None)
            obs.check_acl(fd)
        yield fd


def socket_path(fd, uid, gid):
    path = f"/proc/self/fd/{fd}/reader.sock"
    st = os.lstat(path)
    wire.check(
        stat.S_ISSOCK(st.st_mode)
        and (st.st_uid, st.st_gid, stat.S_IMODE(st.st_mode)) == (uid, gid, 0o660)
    )
    obs.check_acl(path)
    return path


def peer(sock):
    return struct.unpack(
        "3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
    )[1]


def serve():
    uid, client, gid = accounts(READER)
    policy = config("reader.json")
    wire.enrolled(policy)
    with (
        handoff_dir(uid, gid) as fd,
        socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener,
    ):
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        path = f"/proc/self/fd/{fd}/reader.sock"
        if os.path.lexists(path):
            socket_path(fd, uid, gid)
            inode = os.lstat(path).st_ino
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
                probe.settimeout(1)
                try:
                    probe.connect(path)
                except ConnectionRefusedError:
                    wire.check(os.lstat(path).st_ino == inode)
                    os.unlink(path)
                else:
                    raise ValueError("reader already active")
        listener.bind(path)
        os.chmod(path, 0o660)
        socket_path(fd, uid, gid)
        listener.listen(2)
        while True:
            conn, _ = listener.accept()
            with conn:
                try:
                    if peer(conn) != client:
                        continue
                    deadline = time.monotonic() + 20
                    req = wire.framed(conn, 8192, min(deadline, time.monotonic() + 5))
                    reply = wire.read_page(policy, req)
                    wire.send(conn, reply, wire.HELPER_BYTES, deadline)
                except (OSError, ValueError, KeyError, TypeError, OverflowError):
                    continue


def local_read(ids, lane, after, policy):
    uid, _, gid = ids
    with (
        handoff_dir(uid, gid) as fd,
        socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock,
    ):
        deadline = time.monotonic() + 20
        sock.settimeout(2)
        sock.connect(socket_path(fd, uid, gid))
        wire.check(peer(sock) == uid)
        wire.send(
            sock,
            {"v": 1, "lane": lane, "after": after, "policy": policy},
            8192,
            deadline,
        )
        return wire.framed(sock, wire.HELPER_BYTES, deadline)


def forward_config():
    c = config("forwarder.json")
    wire.fields(c, "pi endpoint ca")
    wire.identifier(c["pi"])
    wire.check(c["ca"] in (None, "/etc/wsprry-history/collector-ca.pem"))
    delivery.endpoint(c["endpoint"], c["ca"]).close()
    return c


def loaded_delivery():
    return json.loads((Path(os.environ["CREDENTIALS_DIRECTORY"]) / "delivery").read_bytes())


def upload_once():
    c = loaded_delivery()
    data = sys.stdin.buffer.read(wire.BATCH_BYTES + 1)
    reply = delivery.upload(c["origin"], None, c["token"], data, cadata=c["ca"])
    sys.stdout.buffer.write(wire.encode(reply))


def send_batch(spool, cfg, now, lease_fd):
    batch = spool.batch(now)
    if not batch["records"] or (not spool.batch_limited and len(batch["records"]) < wire.MAX_ITEMS
            and min(r["sample"] for r in batch["records"]) > now - 2):
        return 0.2
    data = wire.encode(batch)
    # The network helper must hold the same file description if its parent dies mid-upload.
    inherited = (lease_fd,) if lease_fd is not None else ()
    result = subprocess.run([sys.executable, "-m", "wsprry_history.station", "upload"],
                            input=data, capture_output=True, check=True, timeout=16, pass_fds=inherited)
    reply = obs.load(result.stdout)
    if "ack" in reply:
        spool.acknowledge(batch, reply["ack"], now, cfg["origin"], cfg["revision"])
        return max(0.2, len(data) / 2**20)
    with spool.db:
        spool.db.execute("INSERT OR REPLACE INTO delivery_attempt VALUES(1,?,?)", (cfg["revision"], str(reply["status"])))
    delay = max(reply["delay"], 60 if reply["status"] in (401, 403) else 1)
    spool.defer(now + int(delay), reply["status"])
    return delay


def delivery_loop(pi, path):
    import sqlite3
    from . import destination

    spool = Spool(path, pi)
    cfg = loaded_delivery()
    failures = 0
    while True:
        delay = 0.2
        try:
            now = int(time.time())
            spool.expire(now)
            # Hold the shared lease through dispatch AND the SQLite acknowledgment transaction.
            with destination.barrier() as lease_fd:
                state = destination.current()
                revision = state["revision"] if state else None
                if cfg["revision"] != revision:
                    return  # systemd reloads the protected credential on worker restart.
                if cfg["origin"]:
                    spool.select_destination(revision)
                    backoff = spool.remote_backoff()
                    if not backoff or backoff[0] <= now:
                        delay = send_batch(spool, cfg, now, lease_fd)
                    else:
                        delay = backoff[0] - now
                failures = 0
        except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            failures += 1
            delay = random.uniform(1, min(60, 2 ** min(failures, 6)))
            print("Insights delivery pending", file=sys.stderr, flush=True)
        time.sleep(min(delay, 60))


def forward():
    import sqlite3

    ids = accounts(FORWARDER)
    c = loaded_delivery()
    path = STATE / "queue.sqlite"
    with (STATE / "forwarder.lock").open("a") as lease:
        fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        spool = Spool(path, c["pi"])
        sender = threading.Thread(
            target=delivery_loop, args=(c["pi"], path), daemon=True
        )
        sender.start()
        while sender.is_alive():
            if spool.draining():
                time.sleep(0.25)
                continue
            more = False
            for lane in wire.LANES:
                try:
                    reply = local_read(ids, lane, *spool.checkpoint(lane))
                    spool.save(reply)
                    more |= reply["next"] != reply["head"]
                except (OSError, sqlite3.Error, ValueError, TypeError, KeyError):
                    try:
                        spool.unavailable(lane, int(time.time()))
                    except (sqlite3.Error, OSError):
                        print(
                            "Insights checkpoint held: bookkeeping unavailable",
                            file=sys.stderr,
                            flush=True,
                        )
            time.sleep(0.01 if more else 0.25)
        raise RuntimeError("delivery worker stopped")


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument(
        "role", choices=["reader", "forwarder", "upload", "status", "receipt"]
    )
    role = cli.parse_args().role
    if role == "reader":
        serve()
    elif role in ("status", "receipt"):
        accounts(FORWARDER)
        from . import destination
        state = destination.current()
        spool = Spool(STATE / "queue.sqlite", (state or forward_config())["pi"])
        print(json.dumps(spool.status() if role == "status" else spool.receipt()))
    elif role == "forwarder":
        forward()
    else:
        accounts(FORWARDER)
        upload_once()


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, TypeError):
        sys.exit(
            "Insights service unavailable: check local provisioning and peer status"
        )
