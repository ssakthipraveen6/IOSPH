"""Tests for Plan 9 Task 10: Gateway log redaction and ReDoS safety."""
import time

import yaml

from sentinel.collect.gateway_config import render_gateway_config
from sentinel.collect.redaction import load_redaction_rules, redact_text
from sentinel.config import Settings
from sentinel.inventory.loader import Inventory


def test_redaction_rules_mask_samples():
    rules = load_redaction_rules()
    cases = [
        ("Authorization: Bearer eyJhbGciOi.abc123.def", "Authorization: ***bearer***"),
        ("Authorization: Basic dXNlcjpwYXNz", "Authorization: ***basic***"),
        ("connecting with password=supersecret host=db1", "connecting with ***kv_secret*** host=db1"),
        ("token: my_tok_123", "***kv_secret***"),
        ("aws key AKIAIOSFODNN7EXAMPLE leaked", "aws key ***aws_key*** leaked"),
        ("card 4111-1111-1111-1111 charged", "card ***card_number*** charged"),
        ("-----BEGIN RSA PRIVATE KEY-----\nABC\n-----END RSA PRIVATE KEY-----", "***private_key***"),
    ]
    for raw, expected in cases:
        assert redact_text(raw, rules) == expected


def test_redaction_patterns_finish_under_10ms_on_64kb_line():
    rules = load_redaction_rules()
    big_line = ("A" * 65500) + " Bearer " + ("B" * 30)
    t0 = time.perf_counter()
    redact_text(big_line, rules)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 10.0, f"Redaction took {elapsed_ms:.2f}ms (limit 10ms)"


def test_gateway_config_places_transform_redact_first_in_logs_pipeline():
    cfg = yaml.safe_load(render_gateway_config(Inventory(), Settings()))
    assert "transform/redact" in cfg["processors"]
    log_procs = cfg["service"]["pipelines"]["logs"]["processors"]
    assert log_procs[0] == "transform/redact"


def test_redaction_rules_are_re2_compatible():
    """The gateway (Go RE2) rejects repeat counts above 1000 and look-arounds."""
    import pytest

    from sentinel.collect.redaction import RedactionRule, check_re2_compatible

    for rule in load_redaction_rules():
        check_re2_compatible(rule)
    with pytest.raises(ValueError):
        check_re2_compatible(RedactionRule(name="x", pattern="a{1,2048}"))
    with pytest.raises(ValueError):
        check_re2_compatible(RedactionRule(name="y", pattern="(?<=a)b"))


def test_timestamps_and_ids_are_not_masked():
    rules = load_redaction_rules()
    for raw in (
        "ts=1732896000123 build=10234567 took 1500ms",
        "trace 1732896000123456789 span ok",
        "artifact sha 9f86d081884c7d659a2feaa0c55ad015",
    ):
        assert redact_text(raw, rules) == raw


def test_long_private_key_is_fully_masked():
    rules = load_redaction_rules()
    body = "A" * 1700
    raw = f"-----BEGIN PRIVATE KEY-----\n{body}\n-----END PRIVATE KEY----- done"
    assert redact_text(raw, rules) == "***private_key*** done"


def test_avi_pipelines_and_attributes_are_redacted(tmp_path):
    from sentinel.collect.redaction import ottl_redaction_statements

    stmts = ottl_redaction_statements()
    assert any(s.startswith("replace_all_patterns(attributes,") for s in stmts)
    assert any('attributes["avi"]' in s for s in stmts)
