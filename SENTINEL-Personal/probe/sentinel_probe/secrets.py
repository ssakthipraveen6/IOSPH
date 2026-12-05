"""Ingest token for the probe and the collector it launches.

The token lives only in this process's memory and in the environment of the
collector child process. It is never written to disk.
"""
from __future__ import annotations

import json
import os
import ssl
import urllib.parse
import urllib.request

from sentinel_probe.config import ProbeConfig


class TokenUnavailable(RuntimeError):
    pass


def _ssl_context(cfg: ProbeConfig) -> ssl.SSLContext:
    ctx = ssl.create_default_context(cafile=cfg.ca_bundle or None)
    if cfg.ccp_client_cert:
        ctx.load_cert_chain(cfg.ccp_client_cert, cfg.ccp_client_key or None)
    return ctx


def fetch_from_ccp(cfg: ProbeConfig, opener=urllib.request.urlopen) -> str:
    if not (cfg.ccp_url and cfg.ccp_app_id and cfg.ccp_safe and cfg.ccp_object):
        raise TokenUnavailable("CyberArk CCP is not configured in probe.json")
    query = urllib.parse.urlencode({"AppID": cfg.ccp_app_id, "Safe": cfg.ccp_safe, "Object": cfg.ccp_object})
    url = f"{cfg.ccp_url.rstrip('/')}/AIMWebService/api/Accounts?{query}"
    with opener(urllib.request.Request(url, method="GET"), timeout=15, context=_ssl_context(cfg)) as resp:
        doc = json.loads(resp.read().decode("utf-8"))
    content = doc.get("Content")
    if not content:
        raise TokenUnavailable("CyberArk CCP returned no Content")
    return str(content)


def ingest_token(cfg: ProbeConfig, opener=urllib.request.urlopen) -> str:
    if cfg.ccp_url:
        return fetch_from_ccp(cfg, opener=opener)
    tok = os.environ.get("SENTINEL_INGEST_TOKEN")
    if tok:
        return tok
    raise TokenUnavailable("No ingest token: set ccp_* in probe.json (production) or SENTINEL_INGEST_TOKEN (staging)")
