"""Plan 19 Step 9: ensure AI layer stays strictly advisory and never imports actions/."""
from pathlib import Path
import re

_IMPORT_ACTIONS_RE = re.compile(r"^\s*(?:from|import)\s+sentinel\.actions\b", re.MULTILINE)


def test_ai_never_imports_actions():
    ai_dir = Path(__file__).parents[2] / "sentinel" / "ai"
    assert ai_dir.is_dir()
    violations: list[str] = []
    for py_file in sorted(ai_dir.rglob("*.py")):
        text = py_file.read_text(encoding="utf-8")
        if _IMPORT_ACTIONS_RE.search(text):
            violations.append(str(py_file))
    assert violations == [], f"sentinel.ai must never import sentinel.actions: {violations}"
