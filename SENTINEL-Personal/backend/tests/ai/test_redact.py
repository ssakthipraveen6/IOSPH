from sentinel.ai.redact import redact


def test_masks_secrets_tokens_emails_and_ips():
    raw = "login failed password=Secret123 Authorization: Bearer eyJhbGciOiJIUzI1NiJ9 user@corp.com from 10.1.2.3"
    masked = redact(raw)
    assert "Secret123" not in masked
    assert "eyJhbGciOiJIUzI1NiJ9" not in masked
    assert "user@corp.com" not in masked
    assert "10.1.2.3" not in masked


def test_masks_private_keys_basic_auth_aws_jwt_and_conn_strings():
    raw = (
        "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEAsecret\n-----END RSA PRIVATE KEY-----\n"
        "https://svc:MyP@ss@git.corp.local/repo "
        "AKIAIOSFODNN7EXAMPLE "
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U "
        "Server=db1;Password=DbSecret99;User=sa"
    )
    masked = redact(raw)
    assert "MIIEowIBAAKCAQEAsecret" not in masked
    assert "MyP@ss" not in masked
    assert "AKIAIOSFODNN7EXAMPLE" not in masked
    assert "dozjgNryP4J3jVmNHl0w5N" not in masked
    assert "DbSecret99" not in masked


def test_masks_domain_user_ipv6_jdbc_uid_cn_and_hostnames():
    raw = (
        r"CORP\jdoe connected from 2001:db8::1 "
        "jdbc:postgresql://db/prod?user=svc_user&password=pw1 "
        "uid=jdoe,cn=John Doe,dc=corp "
        "on host jnk-ctl-01"
    )
    masked = redact(raw, hostnames=["jnk-ctl-01"])
    assert "jdoe" not in masked
    assert "2001:db8::1" not in masked
    assert "svc_user" not in masked
    assert "John Doe" not in masked
    assert "jnk-ctl-01" not in masked
    assert "[HOST]" in masked
