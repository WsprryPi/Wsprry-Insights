"""Entry point embedded in each versioned role archive."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

with ZipFile(sys.argv[0]) as archive:
    manifest = json.loads(archive.read("manifest.json"))
    if sys.argv[1:] == ["--version"]:
        print(manifest["role"], manifest["version"], manifest["commit"])
        sys.exit(0)
    if os.geteuid() or sys.platform != "linux":
        sys.exit("Run the verified installer as root on the selected Linux/systemd host.")
    with tempfile.TemporaryDirectory(dir="/var/tmp", prefix="wsprry-install-") as work:
        # The temporary directory stays private. Installed units and grant files
        # must be readable by their service and migration identities.
        os.umask(0o022)
        archive.extractall(work)
        subprocess.run([sys.executable, "-I", str(Path(work)/"installer"/"host.py"), *sys.argv[1:]],
                       check=True)
