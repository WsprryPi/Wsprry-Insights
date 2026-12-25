#!/usr/bin/python3 -I
"""Detach the disabled Insights station workers and preserve enrollment and data."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

BASE = Path('/etc/wsprry-history')
RECORD = BASE/'station-install.json'
UNITS = Path('/etc/systemd/system')
LIVE = Path('/opt/wsprry-history')
RELEASES = Path('/opt/wsprry-history-releases')
DROP = UNITS/'wsprrypi.service.d/60-history-observation.conf'
WORKERS = ('wsprry-history-reader.service', 'wsprry-history-forwarder.service', 'wsprry-history-provisioned.service')
GUARD = b'[Unit]\nConditionPathExists=!/etc/wsprry-history/station-pending.hold\n'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def trusted(path, directory=False):
    st = path.lstat()
    kind = stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode) and st.st_nlink == 1
    require(kind and st.st_uid == 0 and not st.st_mode & 0o022, f'Unsafe path {path}')


def prop(unit, key):
    return subprocess.check_output(['systemctl', 'show', '--value', '-p', key, unit], text=True).strip()


def plan():
    for folder in (UNITS, LIVE.parent, BASE):
        for path in (*reversed(folder.parents), folder):
            trusted(path, True)
    for name in ('collector-install.json', 'collector-pending.json', 'station-pending.json',
                 'station-pending.hold', 'forwarding.enabled'):
        require(not os.path.lexists(BASE/name), f'Review {BASE/name} before removal')
    require(not os.path.lexists(DROP), 'Disable observation through WsprryPi first')
    # Keep the record until the final reload. A retry can validate the remaining subset.
    guards = [UNITS/(unit+'.d')/'00-insights-upgrade.conf' for unit in WORKERS]
    if not os.path.lexists(RECORD):
        require(not any(os.path.lexists(p) for p in [LIVE, *guards, *(UNITS/u for u in WORKERS)]),
                'Missing station ownership record')
        return []
    trusted(RECORD)
    data = json.loads(RECORD.read_bytes())
    require(data['role'] == 'station' and re.fullmatch('[0-9a-f]{40}', data['commit'])
            and set(data['units']) == set(WORKERS), 'Invalid station receipt')
    remove = []
    for unit, guard in zip(WORKERS, guards):
        path = UNITS/unit
        if os.path.lexists(guard.parent):
            trusted(guard.parent, True)
        if os.path.lexists(guard):
            trusted(guard)
            require(guard.read_bytes() == GUARD, f'Changed guard {guard}')
            remove.append(guard)
        if os.path.lexists(path):
            trusted(path)
            require(hashlib.sha256(path.read_bytes()).hexdigest() == data['units'][unit],
                    f'Changed service {unit}')
            require(prop(unit, 'FragmentPath') == str(path)
                    and prop(unit, 'UnitFileState') in ('static', 'disabled')
                    and set(prop(unit, 'DropInPaths').split()) <= {str(guard)},
                    f'Review service configuration for {unit}')
            remove.append(path)
        else:
            require(prop(unit, 'FragmentPath') in ('', str(path)), f'Foreign unit {unit}')
        require(prop(unit, 'ActiveState') == 'inactive', f'Disable forwarding before removing {unit}')
    if os.path.lexists(LIVE):
        target = RELEASES/('station-'+data['commit'])
        require(LIVE.is_symlink() and LIVE.lstat().st_uid == 0 and LIVE.readlink() == target,
                'Unexpected station runtime link')
        trusted(RELEASES, True)
        trusted(target, True)
        trusted(target/'.complete')
        require((target/'.complete').read_text() == data['commit'], 'Unexpected release identity')
        remove.append(LIVE)
    return remove + [RECORD]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    require(os.geteuid() == 0 and sys.platform == 'linux', 'Requires a Linux station and root')
    os.environ['PATH'] = '/usr/sbin:/usr/bin:/sbin:/bin'
    with os.fdopen(os.open('/run/wsprry-history-install.lock',
                           os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), 'r+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        paths = plan()
        for path in paths:
            print('Remove', path)
        print('Keep station data, accounts, credentials, queue, and cached releases.')
        if not args.apply or not paths:
            return
        require(plan() == paths, 'Station changed during review')
        for path in paths[:-1]:
            path.unlink()
        subprocess.run(['systemctl', 'daemon-reload'], check=True)
        for unit in WORKERS:
            require(prop(unit, 'LoadState') == 'not-found', f'Review remaining unit {unit}')
        RECORD.unlink()


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError, subprocess.CalledProcessError) as error:
        sys.exit(f'Station removal incomplete. {error}')
