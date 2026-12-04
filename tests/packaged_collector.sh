#!/usr/bin/env bash
# Acceptance test on a fresh disposable PostgreSQL 17/systemd host only.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted && $EUID == 0 ]]
umask 077
work=$(mktemp -d)
python3 packaging/build.py --output "$work"
cd "$work"
install -d -m 0700 tls
openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj /CN=localhost -addext subjectAltName=DNS:localhost \
    -keyout tls/key -out tls/chain 2>/dev/null
chmod 0600 tls/key
runuser -u postgres -- createdb 'insights fixture-1'
runuser -u postgres -- createdb insights_sentinel
db(){ runuser -u postgres -- psql -XAt -v ON_ERROR_STOP=1 -d 'insights fixture-1' "$@"; }
sentinel(){ runuser -u postgres -- psql -XAt -d insights_sentinel -c "SELECT to_regnamespace('wsprry_history') IS NULL"; }
install_role(){ python3 -I "$work"/wsprry-history-collector-*.pyz --database 'insights fixture-1' --owner postgres --hostname localhost --chain "$work/tls/chain" --key "$work/tls/key" --activate-fresh; }
runuser -u postgres -- psql -Xv ON_ERROR_STOP=1 -c 'CREATE ROLE fixture_reader; CREATE ROLE fixture_team; GRANT fixture_team TO fixture_reader'
membership(){ db -c "SELECT pg_has_role('fixture_reader','fixture_team','MEMBER')"; }
[[ $(sentinel) == t && $(membership) == t ]]
install_role
[[ $(sentinel) == t && $(db -c 'SELECT max(version) FROM wsprry_history.schema_version') == 8 ]]
systemctl is-active --quiet wsprry-history-ingest
[[ $(systemctl show -P ExecStart wsprry-history-ingest) == *--no-control-socket* ]]
[[ $(systemctl is-enabled wsprry-history-poll) == disabled ]]
for dashboard in station adjustments reception transmission combined frequency; do
    test -s "/usr/share/wsprry-history/grafana/$dashboard.json"
done
digest(){ sha256sum /etc/wsprry-history/credentials/{fence,server-key} /etc/wsprry-history/server-chain.pem; }
before=$(digest)
db -c "INSERT INTO wsprry_history.station(pi,label,evidence) VALUES(repeat('2',32),'fixture','verified test')"
# A restored or mismatched fence must keep the HTTPS writer stopped.
cp --preserve=mode /etc/wsprry-history/credentials/fence "$work/authority"
openssl rand -hex 32 > /etc/wsprry-history/credentials/fence
install_role
[[ $(systemctl show -P ActiveState wsprry-history-ingest) == inactive ]]
cmp -s /etc/wsprry-history/credentials/fence "$work/authority" && exit 1
cp "$work/authority" /etc/wsprry-history/credentials/fence
closed="SELECT count(*) FROM wsprry_history.ingestion_fence"
db -c 'DELETE FROM wsprry_history.ingestion_fence'
install_role
[[ $(db -c "$closed") == 0 && $(digest) == "$before" && $(sentinel) == t ]]
[[ $(db -c 'SELECT count(*) FROM wsprry_history.station') == 1 ]]
runuser -u postgres -- env PGDATABASE='insights fixture-1' /opt/wsprry-history/bin/python -m wsprry_history.admin restore-hold fixture
install_role
[[ $(db -c "$closed") == 0 && $(db -c 'SELECT enabled FROM wsprry_history.station') == f ]]
db -c 'INSERT INTO wsprry_history.schema_version(version) VALUES(900)'
if install_role; then exit 1; fi
[[ $(digest) == "$before" ]]
db -c 'DELETE FROM wsprry_history.schema_version WHERE version=900'
install_role
[[ $(sentinel) == t && $(membership) == t && $(db -c "$closed") == 0 ]]
echo 'Selected database, sentinel, role installation, TLS, populated reruns, closure, restore hold, and unsupported version passed.'
