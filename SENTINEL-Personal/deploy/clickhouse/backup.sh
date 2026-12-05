#!/usr/bin/env bash
set -euo pipefail

NAS_DIR="${NAS_DIR:-/mnt/sentinel-nas/backups/clickhouse}"
mkdir -p "$NAS_DIR"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OK=true
if ! clickhouse-client --query "BACKUP DATABASE sentinel TO Disk('nas', 'ch-${STAMP}')"; then
  OK=false
fi

ls -1dt "$NAS_DIR"/ch-* 2>/dev/null | tail -n +8 | xargs -r rm -rf
SIZE=$(du -sb "$NAS_DIR/ch-${STAMP}" 2>/dev/null | awk '{print $1}' || echo 0)
cat > "$NAS_DIR/backup-status.json" <<EOF
{"name":"clickhouse","finished_at":"$(date -u +%Y-%m-%dT%H:%M:%SZ)","ok":$OK,"size_bytes":${SIZE:-0}}
EOF
