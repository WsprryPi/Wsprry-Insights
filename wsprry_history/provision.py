"""Administrator-only credential transfer to a previously verified SSH host."""

import argparse
import fcntl
import os
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from . import central, delivery
from . import handoff as wire
from .station import CONFIG, forward_config


def protected(path, mode, is_dir=False):
    st = path.lstat()
    wire.check(
        (stat.S_ISDIR if is_dir else stat.S_ISREG)(st.st_mode)
        and st.st_uid == 0
        and stat.S_IMODE(st.st_mode) == mode
    )


def replace(directory, name, data):
    fd, temp = tempfile.mkstemp(dir=directory)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, directory / name)
        dirfd = os.open(directory, os.O_DIRECTORY)
        try:
            os.fsync(dirfd)
        finally:
            os.close(dirfd)
    finally:
        Path(temp).unlink(missing_ok=True)


def install(action):
    wire.check(os.geteuid() == 0)
    directory = CONFIG / "credentials"
    c = forward_config()
    protected(directory, 0o700, True)
    token, backup = directory / "token", directory / "token.previous"
    with (directory / "provision.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if action == "confirm":
            if backup.exists():
                protected(backup, 0o600)
                backup.unlink()
            return
        conn = delivery.endpoint(c["endpoint"], c["ca"])
        try:
            conn.connect()  # Verify the configured collector before installing any credential.
        finally:
            conn.close()
        if action == "rollback":
            protected(backup, 0o600)
            data = backup.read_bytes()
        else:
            data = sys.stdin.buffer.read(99)
        wire.check(
            len(data) in (97, 98)
            and central.BEARER.fullmatch(data.decode("ascii").removesuffix("\n"))
        )
        if token.exists():
            protected(token, 0o600)
            if action == "receive" and token.read_bytes() != data:
                wire.check(not backup.exists())
                replace(directory, "token.previous", token.read_bytes())
        replace(directory, "token", data)
        # Manual deployments retain their original restart semantics until adopted.
        if not (CONFIG / "station-install.json").exists() or (CONFIG / "forwarding.enabled").exists():
            subprocess.run(
                ["systemctl", "restart", "wsprry-history-forwarder.service"], check=True
            )
        if action == "rollback":
            backup.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="op", required=True)
    for op in ("receive", "rollback", "confirm"):
        subs.add_parser(op)
    send = subs.add_parser("send")
    send.add_argument("host")
    send.add_argument("file", type=Path)
    send.add_argument("--known-hosts", type=Path, required=True)
    send.add_argument("--port", type=int, default=22)
    send.add_argument("--identity", type=Path)
    args = parser.parse_args()
    if args.op != "send":
        with open("/run/wsprry-history-install.lock", "a") as lease:
            fcntl.flock(lease, fcntl.LOCK_SH)
            if any(os.path.lexists(CONFIG / name) for name in ("station-pending.json", "station-pending.hold")):
                sys.exit("station installation incomplete; finish the compatible installer before provisioning")
            install(args.op)
        return
    wire.check(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.@-]*", args.host))
    st = args.file.lstat()
    wire.check(
        stat.S_ISREG(st.st_mode)
        and stat.S_IMODE(st.st_mode) == 0o600
        and st.st_uid == os.geteuid()
    )
    wire.check(0 < args.port <= 65535)
    with args.file.open("rb") as secret:
        subprocess.run(
            [
                "ssh",
                "-T",
                "-p",
                str(args.port),
                *(
                    ["-i", str(args.identity), "-o", "IdentitiesOnly=yes"]
                    if args.identity
                    else []
                ),
                "-o",
                "GlobalKnownHostsFile=/dev/null",
                "-o",
                "BatchMode=yes",
                "-o",
                "StrictHostKeyChecking=yes",
                "-o",
                "UserKnownHostsFile=" + str(args.known_hosts.resolve()),
                "--",
                args.host,
                "sudo -n /opt/wsprry-history/bin/python -m wsprry_history.provision receive",
            ],
            stdin=secret,
            check=True,
            timeout=45,
        )


if __name__ == "__main__":
    main()
