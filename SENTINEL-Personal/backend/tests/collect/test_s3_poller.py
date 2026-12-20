from datetime import datetime, timezone

import httpx

from sentinel.collect.pollers.s3 import derive_signing_key, poll_s3_bucket, sign_sigv4


def test_sigv4_signing_key_matches_aws_test_vector():
    # Official AWS Signature Version 4 test suite signing key vector (us-east-1, iam, 20150830)
    key = derive_signing_key(
        "wJalrXUtnFEMI/K7MDENG+bPxRfiCYEXAMPLEKEY",
        "20150830",
        "us-east-1",
        "iam",
    )
    assert key.hex() == "c4afb1cc5771d871763a393e44b703571b55cc28424d1a5e86da6ed3c154a4b9"


def test_sign_sigv4_produces_authorization_header():
    now = datetime(2026, 12, 19, 10, 0, 0, tzinfo=timezone.utc)
    headers = sign_sigv4(
        "GET",
        "https://s3.corp.local/artifactory-bins/?list-type=2&max-keys=1",
        "eu-west-1",
        "AKIAEXAMPLE",
        "SECRETEXAMPLE",
        now=now,
    )
    assert headers["x-amz-date"] == "20261219T100000Z"
    assert headers["Authorization"].startswith("AWS4-HMAC-SHA256 Credential=AKIAEXAMPLE/20261219/eu-west-1/s3/aws4_request")
    assert "SignedHeaders=host;x-amz-content-sha256;x-amz-date" in headers["Authorization"]


def test_poll_s3_bucket_healthy_and_fill_skipped():
    seen: list[tuple[str, str]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append((req.method, str(req.url)))
        assert req.headers.get("Authorization", "").startswith("AWS4-HMAC-SHA256 ")
        return httpx.Response(200)

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        assert poll_s3_bucket("https://FILL-s3.corp.local", "bucket", "eu-west-1", "a", "b", http=http) == []
        samples = poll_s3_bucket(
            "https://s3.corp.local",
            "artifactory-bins",
            "eu-west-1",
            "AKIA",
            "SECRET",
            app="artifactory",
            path_style=True,
            http=http,
        )
    assert seen == [
        ("HEAD", "https://s3.corp.local/artifactory-bins"),
        ("GET", "https://s3.corp.local/artifactory-bins/?list-type=2&max-keys=1"),
    ]
    by_name = {s.name: s.value for s in samples}
    assert by_name["s3_bucket_reachable"] == 1.0
    assert by_name["s3_list_ok"] == 1.0
    assert by_name["s3_request_ms"] >= 0.0
    assert samples[0].labels == {"sentinel_app": "artifactory", "bucket": "artifactory-bins", "region": "eu-west-1"}
