from pathlib import Path


def test_no_insecure_tls():
    root = Path(__file__).parents[1] / "sentinel"
    for py in root.rglob("*.py"):
        src = py.read_text(encoding="utf-8")
        assert "verify=False" not in src, f"verify=False found in {py}"
        if py.name != "net.py":
            assert "httpx.Client(" not in src, f"bare httpx.Client( found in {py}"
