"""Read-only S3 binary-store health check using Python stdlib AWS SigV4 signing.

Performs HeadBucket (HEAD) and ListObjectsV2 (GET ?list-type=2&max-keys=1) with zero
external dependencies (no boto3, no AWS CLI subprocess).
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import hmac
import time
from urllib.parse import quote, urlsplit

import httpx

from sentinel.stores.metrics import Sample

_EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()


def _hmac_sha256(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def derive_signing_key(secret_key: str, date_stamp: str, region: str, service: str = "s3") -> bytes:
    """AWS SigV4 signing key derivation."""
    k_date = _hmac_sha256(("AWS4" + secret_key).encode("utf-8"), date_stamp)
    k_region = _hmac_sha256(k_date, region)
    k_service = _hmac_sha256(k_region, service)
    return _hmac_sha256(k_service, "aws4_request")


def sign_sigv4(
    method: str,
    url: str,
    region: str,
    access_key: str,
    secret_key: str,
    *,
    service: str = "s3",
    now: datetime | None = None,
) -> dict[str, str]:
    """Return HTTP headers signed with AWS Signature Version 4 for an empty-body request."""
    ts = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    amz_date = ts.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = ts.strftime("%Y%m%d")

    parts = urlsplit(url)
    host = parts.netloc
    canonical_uri = quote(parts.path or "/", safe="/-_.~")

    q_items: list[tuple[str, str]] = []
    if parts.query:
        for pair in parts.query.split("&"):
            if "=" in pair:
                k, v = pair.split("=", 1)
                q_items.append((quote(k, safe="-_.~"), quote(v, safe="-_.~")))
            elif pair:
                q_items.append((quote(pair, safe="-_.~"), ""))
    q_items.sort()
    canonical_query = "&".join(f"{k}={v}" for k, v in q_items)

    headers_lower = {
        "host": host,
        "x-amz-content-sha256": _EMPTY_SHA256,
        "x-amz-date": amz_date,
    }
    signed_headers = ";".join(sorted(headers_lower))
    canonical_headers = "".join(f"{k}:{headers_lower[k]}\n" for k in sorted(headers_lower))
    canonical_request = "\n".join(
        [
            method.upper(),
            canonical_uri,
            canonical_query,
            canonical_headers,
            signed_headers,
            _EMPTY_SHA256,
        ]
    )

    credential_scope = f"{date_stamp}/{region}/{service}/aws4_request"
    string_to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            amz_date,
            credential_scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ]
    )
    signing_key = derive_signing_key(secret_key, date_stamp, region, service)
    signature = hmac.new(signing_key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    auth = (
        f"AWS4-HMAC-SHA256 Credential={access_key}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    return {
        "Host": host,
        "x-amz-content-sha256": _EMPTY_SHA256,
        "x-amz-date": amz_date,
        "Authorization": auth,
    }


def _bucket_url(endpoint_url: str, bucket: str, path_style: bool) -> str:
    base = endpoint_url.rstrip("/")
    if path_style:
        return f"{base}/{bucket}"
    parts = urlsplit(base)
    return f"{parts.scheme}://{bucket}.{parts.netloc}"


def poll_s3_bucket(
    endpoint_url: str,
    bucket: str,
    region: str,
    access_key: str,
    secret_key: str,
    *,
    app: str = "artifactory",
    path_style: bool = True,
    http: httpx.Client | None = None,
    now: datetime | None = None,
) -> list[Sample]:
    """Check S3 bucket reachability (`HeadBucket`) and list permission (`ListObjectsV2`)."""
    from sentinel.setup_check import is_placeholder

    if not endpoint_url or is_placeholder(endpoint_url) or not bucket or is_placeholder(bucket):
        return []
    ts = now or datetime.now(timezone.utc)
    labels = {"sentinel_app": app, "bucket": bucket, "region": region}
    b_url = _bucket_url(endpoint_url, bucket, path_style)
    list_url = f"{b_url}/?list-type=2&max-keys=1"

    owns = http is None
    if owns:
        from sentinel.net import make_client

        client = make_client(timeout=10.0)
    else:
        client = http
    reachable = 0.0
    list_ok = 0.0
    t0 = time.perf_counter()
    try:
        h_headers = sign_sigv4("HEAD", b_url, region, access_key, secret_key, now=ts)
        r_head = client.head(b_url, headers=h_headers)
        reachable = 1.0 if r_head.status_code == 200 else 0.0
        l_headers = sign_sigv4("GET", list_url, region, access_key, secret_key, now=ts)
        r_list = client.get(list_url, headers=l_headers)
        list_ok = 1.0 if r_list.status_code == 200 else 0.0
    except httpx.HTTPError:
        pass
    finally:
        if owns:
            client.close()
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return [
        Sample(dict(labels), reachable, ts, "s3_bucket_reachable"),
        Sample(dict(labels), list_ok, ts, "s3_list_ok"),
        Sample(dict(labels), elapsed_ms, ts, "s3_request_ms"),
    ]
