#!/usr/bin/env bash
# Adds SENTINEL's 1-minute log volume rollup, plain app/component/host columns and skip indexes
# to sentinel.otel_logs. Run as root on ch1 only, AFTER the gateway has sent its first logs (the
# exporter creates the table then). Statements use ON CLUSTER sentinel, so ch2 gets them too.
# Safe to run again.
#   sudo bash apply-otel-logs-additions.sh            # waits up to 30 min for the table
# Then set SENTINEL_LOGS_STORED_COLUMNS=true in sentinel.env (API + worker) and restart them.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
CLIENT="${CLICKHOUSE_CLIENT:-clickhouse-client}"
WAIT_S="${WAIT_S:-1800}"
SINCE_DELAY_MIN="${SINCE_DELAY_MIN:-5}"

waited=0
until [[ "$($CLIENT -q "EXISTS TABLE sentinel.otel_logs")" == "1" ]]; do
  (( waited >= WAIT_S )) && { echo "sentinel.otel_logs does not exist yet: start the gateway and send logs first"; exit 1; }
  sleep 10; waited=$((waited + 10))
done

# 1. Volume rollup first. It counts lines from SINCE (a whole minute, SINCE_DELAY_MIN ahead) so
#    no line at or after SINCE can arrive before the view exists on both replicas.
if [[ "$($CLIENT -q "EXISTS TABLE sentinel.otel_logs_volume_1m_mv")" == "1" ]]; then
  echo "Volume rollup already exists; left as it is."
else
  since_s=$(( ($(date -u +%s) / 60 + 1 + SINCE_DELAY_MIN) * 60 ))
  SINCE="$(date -u -d "@$since_s" '+%Y-%m-%d %H:%M:%S')"
  # ON CLUSTER returns only after every replica has run it (or fails, and set -e stops here).
  sed "s/__SINCE__/$SINCE/g" "$HERE/otel-logs-volume-1m.sql" | $CLIENT --multiquery
  if (( $(date -u +%s) >= since_s )); then
    echo "The view took longer than ${SINCE_DELAY_MIN} min to reach every replica, so its first minutes may be short."
    echo "Drop it (README.md 'Log table additions', roll back) and run again with SINCE_DELAY_MIN=15."
    exit 1
  fi
  echo "Volume rollup created; it counts lines from $SINCE UTC."
fi

# 2. Columns and skip indexes.
$CLIENT --multiquery < "$HERE/otel-logs-columns.sql"
echo "Columns app, component, host and indexes idx_app, idx_component, idx_host in place."

# 3. Fill the new columns and indexes for the last 2 days; older parts age out (30-day TTL) and
#    still answer correctly meanwhile (columns are computed on read, indexes just skip less).
for d in "$(date -u +%F)" "$(date -u -d yesterday +%F)"; do
  if [[ "$($CLIENT -q "SELECT count() FROM system.parts WHERE database='sentinel' AND table='otel_logs' AND active AND partition = '$d'")" != "0" ]]; then
    for col in app component host; do
      $CLIENT -q "ALTER TABLE sentinel.otel_logs ON CLUSTER sentinel MATERIALIZE COLUMN $col IN PARTITION '$d'" >/dev/null
    done
    for idx in idx_app idx_component idx_host; do
      $CLIENT -q "ALTER TABLE sentinel.otel_logs ON CLUSTER sentinel MATERIALIZE INDEX $idx IN PARTITION '$d'" >/dev/null
    done
  fi
done
echo "Background fill started for the last 2 days; follow it with:"
echo "  $CLIENT -q \"SELECT command, is_done, latest_fail_reason FROM system.mutations WHERE table='otel_logs' AND NOT is_done\""
