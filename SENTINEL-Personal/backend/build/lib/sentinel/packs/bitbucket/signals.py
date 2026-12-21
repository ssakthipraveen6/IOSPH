"""Mirror metrics emitted when mirror endpoints are configured."""

PRODUCED_BY_COLLECTOR = {
    "bitbucket_mirror_sync_lag_seconds",   # upstream mirrorServers.lastSeenDate of enabled mirrors
    "bitbucket_mirror_last_seen_seconds",
    "bitbucket_mirror_state",              # each mirror's own /status (role: mirror url components)
}
