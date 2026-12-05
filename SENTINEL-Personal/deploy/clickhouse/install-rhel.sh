#!/usr/bin/env bash
# Installs ClickHouse (log store) on RHEL 9. Run as root on each VM:
#   ch1 and ch2 (ROLE=replica) and the coordinator VM (ROLE=keeper).
# Settings: /etc/sentinel/clickhouse.env (template: clickhouse.env.example). Re-runnable.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ENV_FILE="${1:-/etc/sentinel/clickhouse.env}"
[[ -f "$ENV_FILE" ]] || { echo "Missing $ENV_FILE (copy $HERE/clickhouse.env.example)"; exit 2; }
set -a; # shellcheck disable=SC1090
source <(sed -e 's/[[:space:]]*#.*$//' "$ENV_FILE" | grep -E '^[A-Z_]+=')
set +a
if grep -q 'FILL' <(sed -e 's/[[:space:]]*#.*$//' "$ENV_FILE"); then
  echo "Fill in every FILL in $ENV_FILE first:"; grep -n 'FILL' "$ENV_FILE"; exit 2
fi
command -v envsubst >/dev/null || dnf install -y gettext

install_pkgs() {  # package names; from RPM_DIR when set, else from the dnf repository
  if [[ -n "${RPM_DIR:-}" ]]; then
    local files=()
    for p in "$@"; do files+=("$RPM_DIR"/"$p"-[0-9]*.rpm); done
    dnf install -y "${files[@]}"
  else
    dnf install -y "$@"
  fi
}

ccp_get() {  # object name -> secret value on stdout (never written to disk)
  curl -fsS --cert "$CCP_CERT" --key "$CCP_KEY" --cacert "$CA_FILE" \
    --get --data-urlencode "AppID=$CCP_APP_ID" --data-urlencode "Safe=$CCP_SAFE" \
    --data-urlencode "Object=$1" "$CCP_URL/AIMWebService/api/Accounts" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["Content"], end="")'
}

if [[ "$ROLE" == "keeper" ]]; then
  install_pkgs clickhouse-keeper
  for f in server.crt server.key ca.crt; do
    [[ -f /etc/clickhouse-keeper/certs/$f ]] || { echo "Missing /etc/clickhouse-keeper/certs/$f"; exit 2; }
  done
  envsubst '${KEEPER_HOST}' < "$HERE/keeper_config.xml.tmpl" > /etc/clickhouse-keeper/keeper_config.xml
  systemctl enable clickhouse-keeper
  systemctl restart clickhouse-keeper
  echo "Keeper running on $KEEPER_HOST:9281 (TLS)."
  exit 0
fi

[[ "$ROLE" == "replica" ]] || { echo "ROLE must be replica or keeper"; exit 2; }
install_pkgs clickhouse-common-static clickhouse-server clickhouse-client
CH_DIR=/etc/clickhouse-server
mkdir -p "$CH_DIR/config.d" "$CH_DIR/users.d" "$CH_DIR/certs"
for f in server.crt server.key ca.crt; do
  [[ -f "$CH_DIR/certs/$f" ]] || { echo "Missing $CH_DIR/certs/$f"; exit 2; }
done
mountpoint -q "$NAS_MOUNT" || echo "warning: $NAS_MOUNT is not mounted; backups will fail until it is"
mkdir -p "$NAS_MOUNT/backups/clickhouse" 2>/dev/null || true

cp "$HERE/config.d/tls.xml" "$HERE/config.d/storage.xml" "$CH_DIR/config.d/"
envsubst '${CH1_HOST} ${CH2_HOST} ${KEEPER_HOST} ${REPLICA_NAME}' < "$HERE/config.d/cluster.xml.tmpl" > "$CH_DIR/config.d/cluster.xml"

# Hashes only: the passwords stay in this shell and are never written.
CH_RO_SHA256="$(ccp_get "$CH_RO_OBJECT" | sha256sum | cut -d' ' -f1)"
CH_RW_SHA256="$(ccp_get "$CH_RW_OBJECT" | sha256sum | cut -d' ' -f1)"
EMPTY_SHA=e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
[[ "$CH_RO_SHA256" != "$EMPTY_SHA" && "$CH_RW_SHA256" != "$EMPTY_SHA" ]] || { echo "Empty password from CyberArk"; exit 1; }
export CH_RO_SHA256 CH_RW_SHA256
envsubst '${CH_RO_SHA256} ${CH_RW_SHA256}' < "$HERE/users.d/sentinel.xml.tmpl" > "$CH_DIR/users.d/sentinel.xml"
chown -R clickhouse:clickhouse "$CH_DIR/users.d" "$CH_DIR/config.d"
chmod 640 "$CH_DIR/users.d/sentinel.xml"

systemctl enable clickhouse-server
systemctl restart clickhouse-server
for _ in $(seq 1 30); do clickhouse-client -q "SELECT 1" >/dev/null 2>&1 && break; sleep 2; done
clickhouse-client -q "SELECT 1" >/dev/null || { echo "clickhouse-server did not start; see /var/log/clickhouse-server"; exit 1; }
clickhouse-client -q "CREATE DATABASE IF NOT EXISTS sentinel ON CLUSTER sentinel" || true

# Nightly backup to the NAS from the first replica only (data is replicated).
if [[ "$REPLICA_NAME" == "ch1" ]]; then
  install -m 750 "$HERE/backup.sh" /usr/local/bin/sentinel-clickhouse-backup
  echo "30 1 * * * root /usr/local/bin/sentinel-clickhouse-backup >> /var/log/sentinel-clickhouse-backup.log 2>&1" > /etc/cron.d/sentinel-clickhouse-backup
fi
echo "ClickHouse replica $REPLICA_NAME ready (HTTPS 8443, native TLS 9440)."
