#!/usr/bin/env bash
# Adopt a manual host and interrupt the real installer on both sides of migration.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted && $EUID == 0 ]]
umask 022
baseline=$1
work=$(mktemp -d)
public=$(mktemp -d /var/tmp/insights-manual.XXXXXXXX)
chmod 0755 "$public"
cp -r "$baseline/tests" "$baseline/wsprry_history" "$public/"
export PGDATABASE=wsprry_history
db(){ runuser -u postgres -- psql -XAt -v ON_ERROR_STOP=1 "$@"; }
runuser -u postgres -- createdb "$PGDATABASE"
install -d -m 0755 -o root -g root /opt/wsprry-history
/usr/bin/python3 -m venv /opt/wsprry-history
/opt/wsprry-history/bin/pip install "$baseline[server]"
chown root:root /opt/wsprry-history
chmod 0755 /opt/wsprry-history
python3 packaging/build.py --output "$work"
cd /
for migration in schema foundation reception transmission; do db -f "$public/wsprry_history/$migration.sql" > /dev/null; done
db -c 'CREATE TABLE wsprry_history.schema_version(version integer PRIMARY KEY,applied_at timestamptz DEFAULT now()); INSERT INTO wsprry_history.schema_version(version) VALUES(1),(2),(3)'
runuser -u postgres -- env PYTHONPATH="$public/tests" /opt/wsprry-history/bin/python - <<'PY'
import psycopg
from test_collector import examples, PI, SLOT, raw_spot
from wsprry_history import storage, feed
with psycopg.connect(autocommit=True) as db:
    storage.ingest(db, PI, examples())
    storage.refresh(db, SLOT, 3, lambda *_: [feed.parse_row(raw_spot(1,"AA0NT/00",""),SLOT,3)])
PY
unit=wsprry-history-ingest
etc=/etc/wsprry-history
install -d -m 0755 "$etc"
install -d -m 0700 "$etc/credentials"
openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj /CN=localhost -addext subjectAltName=DNS:localhost \
    -keyout "$etc/credentials/server-key" -out "$etc/server-chain.pem" 2>/dev/null
chmod 0600 "$etc/credentials/server-key"
useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$unit"
db -c "CREATE ROLE \"$unit\" LOGIN; GRANT USAGE ON SCHEMA wsprry_history TO \"$unit\"; GRANT SELECT ON wsprry_history.station TO \"$unit\""
db -c "INSERT INTO wsprry_history.station(pi,label,evidence) VALUES(repeat('2',32),'fixture','software fixture'); INSERT INTO wsprry_history.station_key(key_id,pi,digest) VALUES(repeat('3',32),repeat('2',32),decode(repeat('a1',32),'hex'))"
(umask 077; openssl rand -hex 32 > "$etc/credentials/fence")
fence_hash=$(tr -d '\n' < "$etc/credentials/fence" | sha256sum | cut -d' ' -f1)
db -c "INSERT INTO wsprry_history.ingestion_fence VALUES(true,decode('$fence_hash','hex'))" > /dev/null
install -m0644 "$baseline/packaging/systemd/$unit.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now "$unit"
snapshot(){
    for table in frame_evidence receipt publication_binding spot station_key; do
        db -c "SELECT to_jsonb(t)::text FROM wsprry_history.$table t ORDER BY 1" | sha256sum
        [[ $(db -c "SELECT count(*) FROM wsprry_history.$table") -gt 0 ]]
    done
    db -c "SELECT pi,label,evidence,enabled,enrolled_at,administrator FROM wsprry_history.station ORDER BY 1"
    db -c "SELECT encode(digest,'hex') FROM wsprry_history.ingestion_fence" | sha256sum
    sha256sum "$etc/credentials/server-key" "$etc/credentials/fence" "$etc/server-chain.pem"
}
snapshot > "$work/before"
mkdir "$work/shim"
cat > "$work/shim/systemctl" <<'EOF'
#!/bin/bash
set -eu
if [[ $1 == daemon-reload ]]; then
    n=$(cat "$FAULT_COUNT")
    echo $((n+1)) > "$FAULT_COUNT"
    if [[ $((n+1)) == "$FAULT_STEP" ]]; then kill -TERM "$PPID"; exit 1; fi
fi
exec /usr/bin/systemctl "$@"
EOF
chmod 0755 "$work/shim/systemctl"
install_role(){
    /usr/bin/python3 -I "$work"/wsprry-history-collector-*.pyz --database "$PGDATABASE" --owner postgres \
        --hostname localhost --chain "$etc/server-chain.pem" --key "$etc/credentials/server-key"
}
interrupt(){
    echo 0 > "$work/count"
    if PATH="$work/shim:$PATH" FAULT_COUNT="$work/count" FAULT_STEP="$1" install_role; then exit 1; fi
    [[ $(cat "$work/count") == "$1" ]]
}
schema(){ db -c 'SELECT max(version) FROM wsprry_history.schema_version'; }
interrupt 1
[[ $(schema) == 3 && ! -L /opt/wsprry-history ]]
systemctl is-active --quiet "$unit"
interrupt 3
[[ $(schema) == 7 && -f "$etc/collector-pending.hold" ]]
systemctl daemon-reload
systemctl start "$unit"
[[ $(systemctl show -P ActiveState "$unit") == inactive ]]
snapshot > "$work/held"
cmp "$work/before" "$work/held"
install_role
systemctl is-enabled --quiet "$unit"
systemctl is-active --quiet "$unit"
[[ ! -e "$etc/collector-pending.hold" && -d /opt/wsprry-history-releases/manual-venv ]]
install_role
snapshot > "$work/after"
cmp "$work/before" "$work/after"
for table in frame_evidence receipt publication_binding spot station station_key; do
    printf 'Preserved %s %s rows\n' "$(db -c "SELECT count(*) FROM wsprry_history.$table")" "$table"
done
echo 'Populated manual v3 to v7, staged and committed interruptions, durable writer hold, credentials, evidence, publications, and service recovery passed.'
