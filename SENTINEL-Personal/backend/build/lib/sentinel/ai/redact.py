from collections.abc import Iterable
import re

_PATTERNS = [
    (
        re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"),
        "[PRIVATE_KEY]",
    ),
    (re.compile(r"(https?://)[^\s/@:]+:[^\s/]+@"), r"\1[REDACTED]@"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b"), "[JWT]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[AWS_KEY]"),
    (re.compile(r"\b[A-Za-z0-9_.-]+\\[A-Za-z0-9_.-]+\b"), "[USER]"),
    (re.compile(r"(?i)\b(uid|cn)\s*=\s*[^,;]+"), r"\1=[REDACTED]"),
    (
        re.compile(r"(?i)(user|username|password|passwd|pwd|secret|token|api_key)\s*[=:]\s*[^\s;&\"']+"),
        r"\1=[REDACTED]",
    ),
    (re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*"), "Bearer [REDACTED]"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[EMAIL]"),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "[IP]"),
    (re.compile(r"(?<![A-Za-z0-9:])(?:[0-9a-fA-F]{0,4}:){2,7}[0-9a-fA-F]{0,4}(?![A-Za-z0-9:])"), "[IP]"),
]


def redact(text: str, hostnames: Iterable[str] | None = None) -> str:
    """Mask secrets, keys, credentials, emails, IPs, domain users, DNs, and hostnames."""
    out = text
    for pattern, repl in _PATTERNS:
        out = pattern.sub(repl, out)
    from sentinel.collect.redaction import redact_text

    out = redact_text(out)
    if hostnames:
        for h in sorted({str(x) for x in hostnames if x}, key=len, reverse=True):
            out = re.sub(rf"(?i)\b{re.escape(h)}\b", "[HOST]", out)
    return out
