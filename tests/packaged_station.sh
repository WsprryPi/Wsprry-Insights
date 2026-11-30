#!/usr/bin/env bash
# Adopt the pre-package station exactly as documented, with a private offline queue.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted && $EUID == 0 ]]
umask 022
baseline=$1
py=$2
repo=$PWD
work=$(mktemp -d)
base=/etc/wsprry-history
state=/var/lib/wsprry-history-forwarder
service=wsprry-history-forwarder
install -d -o root -g root -m 0755 /opt/wsprry-history
"$py" -m venv /opt/wsprry-history
/opt/wsprry-history/bin/pip install "$baseline"
chown root:root /opt/wsprry-history
chmod 0755 /opt/wsprry-history
stat -c "%U %G %a %n" /opt/wsprry-history
systemd-sysusers "$baseline/packaging/systemd/wsprry-history.sysusers"
install -m 0644 "$baseline"/packaging/systemd/wsprry-history-{reader,forwarder}.service /etc/systemd/system/
install -d -m 0755 "$base"
install -d -m 0700 "$base/credentials"
install -d -m 0700 -o "$service" -g "$service" "$state"
python3 packaging/build.py --output "$work"
# Seed the documented manual spool through its production page-validation path.
cd "$baseline"
PYTHONPATH="$baseline/tests" /opt/wsprry-history/bin/python - "$work" <<'PY'
import json, secrets, sys
from pathlib import Path
from test_transmission import inputs, read
config, inputs_ = inputs()
base = Path("/etc/wsprry-history")
(base/"reader.json").write_text(json.dumps(config))
(base/"forwarder.json").write_text(json.dumps(dict(pi=config["pi"], endpoint="https://localhost:9443", ca=None)))
for name in ("token","token.previous"):
    p = base/"credentials"/name
    p.write_text(secrets.token_hex(16)+"."+secrets.token_hex(32)+"\n")
    p.chmod(0o600)
(Path(sys.argv[1])/"pages.json").write_text(json.dumps([read(config,inputs_,lane) for lane in ("native","pico")]))
PY
cd /
runuser -u "$service" -- /opt/wsprry-history/bin/python -c '
import json,os,sys
from wsprry_history.spool import Spool
from wsprry_history.station import STATE,forward_config
os.umask(0o077)
s=Spool(STATE/"queue.sqlite",forward_config()["pi"])
for page in json.load(sys.stdin): s.save(page)
assert all(s.checkpoint(lane)[0] for lane in ("native","pico"))
assert s.status()["queued"] > 0
' < "$work/pages.json"
before=$(sha256sum "$base"/{reader,forwarder}.json "$base"/credentials/token* "$state/queue.sqlite")
systemctl daemon-reload
install_role(){ "$py" -I "$work"/wsprry-history-station-*.pyz --forwarding "$1"; }
# An incomplete manual installation cannot establish an implicit preference.
mv /etc/systemd/system/wsprry-history-reader.service "$work/manual-reader"
if "$py" -I "$work"/wsprry-history-station-*.pyz > "$work/ambiguous" 2>&1; then exit 1; fi
grep -F 'manual forwarding choice is ambiguous' "$work/ambiguous"
test ! -L /opt/wsprry-history
[[ $(sha256sum "$base"/{reader,forwarder}.json "$base"/credentials/token* "$state/queue.sqlite") == "$before" ]]
mv "$work/manual-reader" /etc/systemd/system/wsprry-history-reader.service
# The recognized manual units are disabled and inactive. Omission adopts that choice.
"$py" -I "$work"/wsprry-history-station-*.pyz
install_role off
[[ $(sha256sum "$base"/{reader,forwarder}.json "$base"/credentials/token* "$state/queue.sqlite") == "$before" ]]
# Parent conditions must precede credential loading; the reader is also scheduled by Wants.
mv "$base/credentials/token" "$work/token"
install_role on
systemctl start wsprry-history-forwarder
for unit in reader forwarder; do
    [[ $(systemctl show -P ActiveState "wsprry-history-$unit") == inactive ]]
    [[ $(systemctl show -P NRestarts "wsprry-history-$unit") == 0 ]]
done
/opt/wsprry-history/bin/python -m wsprry_history.install_status | grep -F 'installed, awaiting enrollment'
install_role off
mv "$work/token" "$base/credentials/token"
systemctl start wsprry-history-forwarder
[[ $(systemctl show -P ActiveState wsprry-history-reader) == inactive ]]
[[ $(sha256sum "$base"/{reader,forwarder}.json "$base"/credentials/token* "$state/queue.sqlite") == "$before" ]]
echo 'Manual installation, queue IDs and both checkpoints, current and pending rotation tokens, opt-out, and pending boot gates passed.'

# Day-to-day control runs from the installed environment with no archive available.
mv "$work"/wsprry-history-station-*.pyz "$work/offline-archive"
control(){ /opt/wsprry-history/bin/python -I -m wsprry_history.station_control "$@"; }
control disable | jq -e '.ok and (.forwarding == false) and .forwarder_boot == "disabled"'
mv "$base/credentials/token" "$work/token"
for unused in 1 2; do
    (umask 000; control enable) | jq -e '.ok and .forwarding and .enrollment == "pending" and .reader == "inactive" and .forwarder == "inactive"'
done
printf '{' > "$base/forwarder.json.invalid"
mv "$base/forwarder.json" "$work/forwarder.json"
mv "$base/forwarder.json.invalid" "$base/forwarder.json"
if control enable > "$work/error"; then exit 1; fi
jq -e '.error == "invalid_configuration"' "$work/error"
control disable | jq -e '.ok and .enrollment == "invalid" and .invalid_input == "forwarder.json" and (.forwarding == false)'
mv "$work/forwarder.json" "$base/forwarder.json"
mv "$work/token" "$base/credentials/token"
touch "$base/station-pending.hold"
if control enable > "$work/error"; then exit 1; fi
jq -e '.error == "installation_incomplete"' "$work/error"
if /opt/wsprry-history/bin/python -I -m wsprry_history.provision confirm > "$work/confirm" 2>&1; then exit 1; fi
test -f "$base/credentials/token.previous"
unlink "$base/station-pending.hold"
if runuser -u nobody -- /opt/wsprry-history/bin/python -I -m wsprry_history.station_control enable > "$work/error"; then exit 1; fi
jq -e '.error == "permission_denied"' "$work/error"
control status | jq -e '.ok and (.forwarding == false) and .enrollment == "ready"'


# Terminate a real, locked control immediately after its marker is durable.
mv "$base/credentials/token" "$work/token"
if /opt/wsprry-history/bin/python -I - <<'PYTHON'
import os
from wsprry_history import station_control as control
save = control.save_choice
def interrupted(enabled):
    save(enabled)
    os._exit(77)
control.save_choice = interrupted
control.execute("enable")
PYTHON
then exit 1; else [[ $? == 77 ]]; fi
control status | jq -e '.forwarding and .forwarder_boot == "disabled"'
control enable | jq -e '.forwarding and .forwarder_boot == "enabled" and .enrollment == "pending"'

# Interrupt a no-choice upgrade after quiescence. Queue another mutation behind
# the actual installer lock and require it to see the persisted hold on release.
mkdir "$work/shim"
cat > "$work/shim/systemctl" <<'SH'
#!/bin/bash
set -eu
if [[ "$1" == stop && -f /etc/wsprry-history/station-pending.hold ]]; then
    /usr/bin/systemctl "$@"
    touch "$SYNC/stopped"
    read -r _ < "$SYNC/release"
    kill -TERM "$PPID"
    exit 77
fi
exec /usr/bin/systemctl "$@"
SH
chmod 0755 "$work/shim/systemctl"
mkfifo "$work/release"
PATH="$work/shim:$PATH" SYNC="$work" "$py" -I "$work/offline-archive" >"$work/interruption" 2>&1 &
installer=$!
for _ in {1..200}; do [[ -f "$work/stopped" ]] && break; sleep .1; done
test -f "$work/stopped"
control disable > "$work/concurrent" &
caller=$!
control request-destination 00000000000000000000000000000000 obsolete https://other.fixture 00000000000000000000000000000000 > "$work/upgrade-request" &
request_caller=$!
sleep .3
kill -0 "$caller"
kill -0 "$request_caller"
echo continue > "$work/release"
if wait "$installer"; then exit 1; fi
if wait "$caller"; then exit 1; fi
if wait "$request_caller"; then exit 1; fi
jq -e '.error == "installation_incomplete"' "$work/concurrent"
jq -e '.error == "installation_incomplete"' "$work/upgrade-request"
test -f "$base/forwarding.enabled"
"$py" -I "$work/offline-archive"
control status | jq -e '.forwarding and .forwarder_boot == "enabled" and .enrollment == "pending"'
control disable
mv "$work/token" "$base/credentials/token"
[[ $(sha256sum "$base"/{reader,forwarder}.json "$base"/credentials/token* "$state/queue.sqlite") == "$before" ]]

# The first request may arrive on a station with only its trusted reader identity.
pi_id=$(jq -r .pi "$base/reader.json")
mv "$base/forwarder.json" "$work/original-forwarder"
mv "$base/credentials/token" "$work/original-token"
dest(){ control destination; }
revision=$(dest | jq -er .revision)
origin=https://new.fixture:8444
request=11111111111111111111111111111111
args=(request-destination "$pi_id" "$revision" "$origin" "$request")
if runuser -u nobody -- /opt/wsprry-history/bin/python -I -m wsprry_history.station_control "${args[@]}" > "$work/error"; then exit 1; fi
jq -e '.error == "permission_denied"' "$work/error"
if control request-destination 00000000000000000000000000000000 "$revision" "$origin" "$request"; then exit 1; fi
test ! -e "$base/station-destinations.sqlite"
# A dispatched delivery owns the shared barrier through its local acknowledgment.
mkfifo "$work/delivery-release"
( exec 7<"$base/station-delivery.lock"; flock -s 7; touch "$work/dispatched"; read -r _ < "$work/delivery-release" ) &
delivery=$!
for _ in {1..100}; do [[ -f "$work/dispatched" ]] && break; sleep .05; done
test -f "$work/dispatched"
control "${args[@]}" > "$work/destination-response" &
mutation=$!
for _ in {1..100}; do
    if ! flock -n /run/wsprry-history-install.lock true; then break; fi
    sleep .05
done
if flock -n /run/wsprry-history-install.lock true; then exit 1; fi
kill -0 "$mutation"
test ! -e "$base/station-destinations.sqlite"
# Queue competing callers after the first request has taken the administrative
# lease. Their old previews must fail once that request publishes its move.
control request-destination "$pi_id" "$revision" https://other.fixture 22222222222222222222222222222222 > "$work/competitor" &
competitor=$!
control enable-destination "$pi_id" "$revision" "$origin" > "$work/activation" &
activation=$!
/opt/wsprry-history/bin/python -I -m wsprry_history.provision rollback --destination "$pi_id" "$revision" "$origin" > "$work/rollback" 2>&1 &
rollback=$!
echo acknowledged > "$work/delivery-release"
wait "$delivery" "$mutation"
if wait "$competitor"; then exit 1; fi
if wait "$activation"; then exit 1; fi
if wait "$rollback"; then exit 1; fi
jq -e '.error == "stale_revision"' "$work/competitor" "$work/activation"
grep -Fx 'stale_revision' "$work/rollback"
jq -e --arg origin "$origin" '.pending == $origin and .active == null and (.forwarding|not)' "$work/destination-response"
pending=$(dest | jq -er .revision)
control "${args[@]}" | jq -e --arg rev "$pending" '.revision == $rev'
if control enable-destination "$pi_id" "$revision" "$origin"; then exit 1; fi
if control request-destination "$pi_id" "$revision" https://other.fixture "$request"; then exit 1; fi
control enable-destination "$pi_id" "$pending" "$origin" | jq -e '.forwarding and (.upload_permitted|not) and .forwarder == "active"'
control disable | jq -e '(.forwarding|not) and .forwarder == "inactive"'
"$py" -I "$work/offline-archive"
dest | jq -e --arg rev "$pending" '.revision == $rev and .enrollment == "pending" and (.upload_permitted|not)'
