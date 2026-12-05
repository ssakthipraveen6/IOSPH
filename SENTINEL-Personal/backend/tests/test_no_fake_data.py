"""CI guard against made-up numbers or random generators outside demo mode."""
import ast
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
BACKEND_SRC = ROOT / "backend" / "sentinel"
FRONTEND_SRC = ROOT / "frontend" / "src"

_FORBIDDEN_IMPORTS = {"random", "faker"}
_MEASUREMENT_KEYS = {"availability", "latency", "uptime", "p95", "days_left", "seats_used", "burn_rate"}


def test_no_random_or_faker_in_backend_non_demo():
    for py_file in BACKEND_SRC.rglob("*.py"):
        rel = py_file.relative_to(BACKEND_SRC).as_posix()
        if rel.startswith("demo/"):
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in _FORBIDDEN_IMPORTS, f"Forbidden import {alias.name} in {rel}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in _FORBIDDEN_IMPORTS, f"Forbidden import {node.module} in {rel}"


def test_no_math_random_or_faker_in_frontend_non_demo():
    for ts_file in list(FRONTEND_SRC.rglob("*.ts")) + list(FRONTEND_SRC.rglob("*.tsx")):
        rel = ts_file.relative_to(FRONTEND_SRC).as_posix()
        if rel.startswith("demo/") or ".test." in rel:
            continue
        text = ts_file.read_text(encoding="utf-8")
        assert "Math.random" not in text, f"Forbidden Math.random in {rel}"
        assert not re.search(r"\bfaker\b", text, re.IGNORECASE), f"Forbidden faker in {rel}"


def test_no_hardcoded_nonzero_measurement_literals_in_api_or_packs():
    for folder in (BACKEND_SRC / "api", BACKEND_SRC / "packs"):
        for py_file in folder.rglob("*.py"):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Return) and isinstance(node.value, ast.Dict):
                    for k_node, v_node in zip(node.value.keys, node.value.values):
                        if isinstance(k_node, ast.Constant) and isinstance(k_node.value, str):
                            if k_node.value in _MEASUREMENT_KEYS and isinstance(v_node, ast.Constant):
                                if isinstance(v_node.value, (int, float)) and v_node.value not in (0, 0.0):
                                    raise AssertionError(
                                        f"Hardcoded non-zero measurement {k_node.value}={v_node.value} in {py_file}"
                                    )
