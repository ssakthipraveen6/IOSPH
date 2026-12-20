"""Metrics the Nexus IQ rules read that other collectors write."""

PRODUCED_BY_COLLECTOR = {
    "avi_pool_member_enabled",       # Avi poller: pool config servers[].enabled (which node takes traffic)
    "nexusiq_healthcheck_ok",        # admin port /healthcheck, only when it answers
}
