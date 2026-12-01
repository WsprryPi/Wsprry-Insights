#!/usr/bin/env bash
# Run only on the dedicated disposable GitHub-hosted VM. No station addresses.
set -Eeuo pipefail
trap 'echo "Fixture failed at line $LINENO" >&2' ERR
[[ "${GITHUB_ACTIONS:-}" == true && "${RUNNER_ENVIRONMENT:-}" == github-hosted && $EUID == 0 ]]
repo=$PWD
pi_src=$1
py=$2
export PGDATABASE=wsprry_history
station=22222222222222222222222222222222
pico=11111111111111111111111111111111
assignment=33333333333333333333333333333333
service=wsprry-history
base=/etc/$service
opt=/opt/$service/bin
work=$(mktemp -d)
cd "$pi_src/src"
c++ -O1 -std=c++20 -UNDEBUG -pthread -I. -IWSPR-Transmitter/src -IChipset-Offsets/src "$repo/tests/producer_capacity.cpp" WSPR-Reference/src/wspr/wspr_ref_encoder.cpp history_udp/{wire,receipts}.cpp history_observation.cpp history_observation_protocol.cpp history_observation_transport.cpp -lcrypto -lsqlite3 -o "$work/producer"
cd "$repo"
"$py" -m venv /opt/$service
"$opt/pip" install '.[server]'
systemd-sysusers "$repo/packaging/systemd/wsprry-history.sysusers"
useradd --system --user-group --no-create-home --shell /usr/sbin/nologin wsprry-history-ingest
install -d -m 0755 "$base"
install -d -m 0700 "$base/credentials"
install -m 0644 packaging/systemd/*.service /etc/systemd/system/
cd /
systemctl daemon-reload
systemctl start postgresql
runuser -u postgres -- createuser wsprry-history-ingest
runuser -u postgres -- createdb wsprry_history
runuser -u postgres -- "$opt/python" -m wsprry_history init
runuser -u postgres -- psql -v ON_ERROR_STOP=1 < "$repo/packaging/systemd/ingest-grants.sql"
runuser -u postgres -- "$opt/python" -m wsprry_history.admin enroll "$station" "Synthetic producer" "Pinned isolated fixture"
runuser -u postgres -- "$opt/python" -m wsprry_history.admin commission "$station" "$pico" "$assignment" 1 "Pinned signed fixtures"
transfer=$(runuser -u postgres -- mktemp -d)
runuser -u postgres -- "$opt/python" -m wsprry_history.admin activate "$transfer/fence"
runuser -u postgres -- "$opt/python" -m wsprry_history.admin issue "$station" "$transfer/token"
install -m 0600 "$transfer/fence" "$base/credentials/fence"
install -m 0600 "$transfer/token" "$base/credentials/token"
umask 077
openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj '/CN=History fixture CA' -keyout "$work/ca.key" -out "$work/ca.crt" 2>/dev/null
openssl req -new -newkey rsa:2048 -nodes -subj '/CN=localhost' -keyout "$base/credentials/server-key" -out "$work/server.csr" 2>/dev/null
echo 'subjectAltName=DNS:localhost' > "$work/extensions"
openssl x509 -req -in "$work/server.csr" -CA "$work/ca.crt" -CAkey "$work/ca.key" -CAcreateserial -days 2 -extfile "$work/extensions" -out "$base/server-chain.pem"
install -m 0644 "$work/ca.crt" "$base/collector-ca.pem"
chmod 0644 "$base/server-chain.pem"
echo "{\"pi\":\"$station\",\"assignments\":[{\"pico\":\"$pico\",\"assignment\":\"$assignment\",\"epoch\":\"1\"}]}" > "$base/reader.json"
echo "{\"pi\":\"$station\",\"endpoint\":\"https://localhost:8443\",\"ca\":\"$base/collector-ca.pem\"}" > "$base/forwarder.json"
chmod 0644 "$base/reader.json" "$base/forwarder.json"
mkfifo "$work/lifetime"
exec 9<>"$work/lifetime"
install -d -m 0700 "$work/receipts" "$work/capacity"
vectors="$pi_src/docs/development/history-observation/pico-udp/fixtures.json"
"$work/producer" "$vectors" "$work/capacity"
"$work/producer" "$vectors" "$work/receipts" --serve <&9 > "$work/producer.log" &
producer=$!
trap 'systemctl stop wsprry-history-forwarder wsprry-history-reader wsprry-history-ingest || true; kill "$producer" 2>/dev/null || true' EXIT
for i in {1..50}; do [[ -S /run/wsprrypi-observation/producer.sock ]] && break; sleep .1; done
grep -q ready "$work/producer.log"
touch "$base/forwarding.enabled"
systemctl start wsprry-history-ingest wsprry-history-forwarder
sql(){ runuser -u postgres -- psql -qAt -v ON_ERROR_STOP=1 -c "$1"; }
wait_for(){ for i in {1..60}; do [[ "$(sql "$1")" == "$2" ]] && return 0; sleep 1; done; systemctl status wsprry-history-{ingest,forwarder,reader} --no-pager || true; return 1; }
wait_for 'select count(*)>0 from wsprry_history.delivery' t
wait_for "select count(*) from wsprry_history.transmission_timeline where family='pico'" 7
wait_for "select count(*) from wsprry_history.transmission_timeline where family='pico' and selector=jsonb_build_object('state','selected','i2c_pattern',165)" 1
wait_for "select count(*) from wsprry_history.delivery where lane='native' and kind='event'" 1
[[ "$(sql "select count(*) from wsprry_history.transmission_timeline where family='pi'")" == 0 ]]
[[ "$(sql "select count(*) from wsprry_history.transmission_timeline where mode='dfcw' and payload50 is null")" == 1 ]]
[[ "$(sql "select count(distinct wspr_frame->>'type') from wsprry_history.transmission_timeline")" == 3 ]]
for unit in reader forwarder; do
  pid=$(systemctl show -p MainPID --value "wsprry-history-$unit")
  [[ "$pid" -gt 1 ]]
  grep -Eq '^NoNewPrivs:[[:space:]]+1' "/proc/$pid/status"
  grep -Eq '^CapEff:[[:space:]]+0+$' "/proc/$pid/status"
  if [[ $unit == reader ]]; then
    [[ "$(readlink /proc/$pid/ns/net)" != "$(readlink /proc/1/ns/net)" ]]
    [[ ! -r "/proc/$pid/root/run/credentials/wsprry-history-forwarder.service/delivery" ]]
  fi
done
if runuser -u wsprry-history-forwarder -- test -r "$base/credentials/token"; then exit 1; fi
if runuser -u wsprry-history-forwarder -- test -x /run/wsprrypi-observation; then exit 1; fi
# Hold central delivery unavailable, restart only the forwarder, and recover retained data.
systemctl stop wsprry-history-ingest
systemctl stop wsprry-history-reader
sleep 4
systemctl restart wsprry-history-forwarder
systemctl start wsprry-history-ingest
wait_for "select count(*)>0 from wsprry_history.collection_health where reachability='unavailable'" t
kill -0 "$producer"
echo 'Pinned producer, packaged identities, systemd restrictions, TLS, spool restart, and PostgreSQL recovery passed.'
# A loopback-only SSH listener, fresh host key and restricted transfer key exercise the operator commands.
ssh-keygen -q -t ed25519 -N '' -f "$work/ssh-host"
ssh-keygen -q -t ed25519 -N '' -f "$work/ssh-client"
printf 'restrict,command="%s/python -m wsprry_history.provision receive" %s\n' "$opt" "$(cat "$work/ssh-client.pub")" > /root/history-fixture-authorized-keys
printf '[127.0.0.1]:22553 %s\n' "$(cat "$work/ssh-host.pub")" > "$work/known_hosts"
mkdir -p /run/sshd
cat > "$work/sshd_config" <<EOF
Port 22553
ListenAddress 127.0.0.1
PidFile $work/sshd.pid
HostKey $work/ssh-host
AuthorizedKeysFile /root/history-fixture-authorized-keys
AllowUsers root
PermitRootLogin forced-commands-only
UsePAM yes
PasswordAuthentication no
KbdInteractiveAuthentication no
AllowTcpForwarding no
EOF
/usr/sbin/sshd -f "$work/sshd_config"
prior=$(sql "select key_id from wsprry_history.station_key")
runuser -u postgres -- "$opt/python" -m wsprry_history.admin rotate "$station" "$prior" "$transfer/next"
install -m 0600 "$transfer/next" "$work/next"
provision(){ "$opt/python" -m wsprry_history.provision send root@127.0.0.1 "$work/next" --known-hosts "$work/known_hosts" --port 22553 --identity "$work/ssh-client"; }
# Closed fence allows TLS verification but prevents first delivery while qualifying rollback.
runuser -u postgres -- "$opt/python" -m wsprry_history.admin close
reader_pid=$(systemctl show -p MainPID --value wsprry-history-reader)
provision
cmp -s "$base/credentials/token.previous" "$transfer/token"
"$opt/python" -m wsprry_history.provision rollback
cmp -s "$base/credentials/token" "$transfer/token"
provision
runuser -u postgres -- "$opt/python" -m wsprry_history.admin activate "$transfer/new-fence"
install -m 0600 "$transfer/new-fence" "$base/credentials/fence"
systemctl restart wsprry-history-ingest
[[ "$(systemctl show -p MainPID --value wsprry-history-reader)" == "$reader_pid" ]]
systemctl stop wsprry-history-reader
sleep 3
systemctl start wsprry-history-reader
wait_for "select first_delivery is not null from wsprry_history.station_key where replaces is not null" t
[[ "$(sql "select retired is not null from wsprry_history.station_key where key_id='$prior'")" == t ]]
"$opt/python" -m wsprry_history.provision confirm
[[ ! -e "$base/credentials/token.previous" ]]
kill "$(cat "$work/sshd.pid")"
unlink "$work/next"
unlink "$transfer/next"
unlink "$transfer/token"
kill -0 "$producer"
echo 'Verified SSH transfer, TLS preflight, rollback before first receipt, and forwarder-only rotation passed.'


# Exercise an actual expired producer checkpoint through systemd, TLS, and PostgreSQL.
# Keep 141 unissued until the spool has durably advanced to 140 with its loss record.
scope=01.ffffffffffffffffffffffffffffffff.
spool=/var/lib/wsprry-history-forwarder/queue.sqlite
wait_checkpoint(){
    for i in {1..60}; do
        [[ $(runuser -u wsprry-history-forwarder -- python3 -c 'import sqlite3,sys; print(sqlite3.connect(sys.argv[1]).execute("SELECT pos FROM checkpoint WHERE lane=?",("pico",)).fetchone()[0])' "$spool") == "$scope$1" ]] && return 0
        sleep 1
    done
    return 1
}
echo 'publish 100' >&9
wait_checkpoint 100
systemctl stop wsprry-history-forwarder wsprry-history-ingest
echo 'publish 140' >&9
echo 'age' >&9
for i in {1..60}; do grep -q '^age ' "$work/producer.log" && break; sleep .25; done
grep -q '^age .*"floor_ordinal":"140"' "$work/producer.log"
systemctl start wsprry-history-forwarder
wait_checkpoint 140
runuser -u wsprry-history-forwarder -- python3 - "$spool" <<'CHECK'
import json, sqlite3, sys
with sqlite3.connect(sys.argv[1]) as db:
    rows = [json.loads(data) for (data,) in db.execute("SELECT payload FROM queue")]
assert [r["body"] for r in rows if r["lane"]=="pico" and r["body"].get("reason")=="source_window"] == [
    {"reason":"source_window", "first_ordinal":101, "last_ordinal":140, "publications":40}]
CHECK
systemctl restart wsprry-history-forwarder
echo 'publish 141' >&9
wait_checkpoint 141
systemctl start wsprry-history-ingest
wait_for "select count(*) from wsprry_history.publication_gaps where pi='$station' and lane='pico' and first_ordinal=101 and last_ordinal=140 and missing_publications=40 and missed_transmissions is null" 1
wait_for "select count(*) from wsprry_history.publication_binding p join wsprry_history.completed c using(frame_key) where p.pi='$station' and p.position='${scope}141'" 1
echo 'Verified producer checkpoint 100, atomic gap 101–140, offline forwarder restart, and one retained projection at 141.'
