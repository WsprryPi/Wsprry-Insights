"""Build reproducible role installers from committed Git objects (standard library only)."""

import argparse
import ast
import hashlib
import io
import json
import subprocess
import tarfile
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def build(revision, output):
    commit = git("rev-parse", "--verify", revision + "^{commit}").decode().strip()
    with tarfile.open(fileobj=io.BytesIO(git("archive", commit))) as tar:
        files = {m.name: tar.extractfile(m).read() for m in tar if m.isfile()}
    version = next(ast.literal_eval(line.partition("=")[2].strip())
                   for line in files["pyproject.toml"].decode().splitlines() if line.startswith("version ="))
    output.mkdir(parents=True, exist_ok=True)
    for role in ("collector", "station"):
        payload = {"__main__.py": files["packaging/install/bootstrap.py"],
                   "manifest.json": json.dumps(dict(role=role, version=version, commit=commit)).encode()}
        for name, data in files.items():
            if name.startswith(("wsprry_history/", "licenses/")) or name in (
                "README.md", "pyproject.toml", "LICENSE", "THIRD_PARTY_NOTICES.md"
            ):
                payload["source/" + name] = data
            if name.startswith("packaging/install/") and name.endswith(".py") and not name.endswith("bootstrap.py"):
                payload["installer/" + Path(name).name] = data
            if name.startswith("packaging/systemd/"):
                station = any(s in name for s in ("reader", "forwarder", "provisioned", ".sysusers"))
                if station == (role == "station"):
                    payload["assets/" + Path(name).name] = data
            if role == "collector" and name.startswith("grafana/") and name.endswith(".json"):
                payload["assets/" + name] = data
        path = output / f"wsprry-history-{role}-{version}.pyz"
        with ZipFile(path, "w", ZIP_STORED) as archive:
            for name, data in sorted(payload.items()):
                info = ZipInfo(name)
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                archive.writestr(info, data)
        print(hashlib.sha256(path.read_bytes()).hexdigest(), path)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--revision", default="HEAD")
    cli.add_argument("--output", required=True, type=Path)
    args = cli.parse_args()
    build(args.revision, args.output)
