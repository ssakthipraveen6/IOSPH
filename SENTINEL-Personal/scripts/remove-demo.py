"""Safe demo cleanup utility for SENTINEL-Personal.

Usage (from SENTINEL-Personal/):
  python scripts/remove-demo.py                   # dry-run (default, changes nothing)
  python scripts/remove-demo.py --apply           # disable demo env, hide UI DEMO button, back up & delete fixtures/*demo*
  python scripts/remove-demo.py --apply --delete-demo-package
                                                  # also delete backend/sentinel/demo/ (ONLY after removing imports listed by --check)
  python scripts/remove-demo.py --check           # list remaining code/test references to demo modules/flags

Why it does NOT blindly delete backend/sentinel/demo/:
  ~31 backend source files import `sentinel.demo` or check `demo_env` / `stg_demo`.
  Deleting that folder before removing those imports would cause ModuleNotFoundError on startup.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

DEMO_FIXTURE_DIRS = [
    ROOT / "fixtures" / "demo",
    ROOT / "fixtures" / "inventory-demo",
    ROOT / "fixtures" / "excel-dashboards-demo",
]
DEMO_PACKAGE_DIR = ROOT / "backend" / "sentinel" / "demo"
ENV_SWITCH_FILE = ROOT / "frontend" / "src" / "shell" / "EnvSwitch.tsx"
CONFIG_ENV_FILES = [
    ROOT / "config" / "sentinel.env",
    ROOT / "backend" / "sentinel.env",
    ROOT / "backend" / "sentinel.dev.env",
]

_REF_RE = re.compile(r"sentinel\.demo|demo_env|stg_demo|inventory-demo")
_ENV_FLAG_RE = re.compile(r"^(SENTINEL_DEMO_ENV\s*=\s*).*$", re.MULTILINE)


def _find_references(base: Path, exts: tuple[str, ...]) -> list[tuple[Path, int, str]]:
    hits: list[tuple[Path, int, str]] = []
    if not base.exists():
        return hits
    for p in sorted(base.rglob("*")):
        if not p.is_file() or not p.name.endswith(exts):
            continue
        if DEMO_PACKAGE_DIR in p.parents or "__pycache__" in p.parts:
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            if _REF_RE.search(line):
                hits.append((p.relative_to(ROOT), lineno, line.strip()))
    return hits


def _disable_env_flags(apply: bool) -> list[str]:
    actions: list[str] = []
    for path in CONFIG_ENV_FILES:
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        if _ENV_FLAG_RE.search(text):
            new_text = _ENV_FLAG_RE.sub(r"\1false", text)
            if new_text != text:
                actions.append(f"Set SENTINEL_DEMO_ENV=false in {path.relative_to(ROOT)}")
                if apply:
                    path.write_text(new_text, encoding="utf-8")
        else:
            actions.append(f"Append SENTINEL_DEMO_ENV=false to {path.relative_to(ROOT)}")
            if apply:
                sep = "" if text.endswith("\n") else "\n"
                path.write_text(f"{text}{sep}SENTINEL_DEMO_ENV=false\n", encoding="utf-8")
    return actions


def _hide_ui_demo_button(apply: bool) -> list[str]:
    if not ENV_SWITCH_FILE.is_file():
        return [f"Skip missing {ENV_SWITCH_FILE.relative_to(ROOT)}"]
    text = ENV_SWITCH_FILE.read_text(encoding="utf-8")
    old = "{environments.map((env) => {"
    new = '{environments.filter((env) => env !== "stg_demo").map((env) => {'
    if new in text:
        return ["UI DEMO button already hidden in frontend/src/shell/EnvSwitch.tsx"]
    if old not in text:
        return ["Could not match EnvSwitch.tsx map line; inspect manually."]
    if apply:
        ENV_SWITCH_FILE.write_text(text.replace(old, new, 1), encoding="utf-8")
    return ["Hide DEMO (stg_demo) button in frontend/src/shell/EnvSwitch.tsx"]


def _remove_dirs(dirs: list[Path], backup_dir: Path | None, apply: bool) -> list[str]:
    actions: list[str] = []
    for d in dirs:
        if not d.exists():
            continue
        rel = d.relative_to(ROOT)
        actions.append(f"Delete directory {rel}" + (f" (backed up to {backup_dir.relative_to(ROOT)})" if backup_dir else ""))
        if apply:
            if backup_dir is not None:
                dest = backup_dir / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(d, dest, dirs_exist_ok=True)
            shutil.rmtree(d)
    return actions


def main() -> int:
    parser = argparse.ArgumentParser(description="Safely disable and remove SENTINEL demo data/UI.")
    parser.add_argument("--apply", action="store_true", help="Apply changes (default is dry-run).")
    parser.add_argument("--no-backup", action="store_true", help="Do not copy deleted directories into backups/.")
    parser.add_argument(
        "--delete-demo-package",
        action="store_true",
        help="Also delete backend/sentinel/demo/ (fails if backend imports still reference sentinel.demo).",
    )
    parser.add_argument("--check", action="store_true", help="List remaining references to demo code and exit.")
    args = parser.parse_args()

    backend_refs = _find_references(ROOT / "backend" / "sentinel", (".py",))
    frontend_refs = _find_references(ROOT / "frontend" / "src", (".ts", ".tsx"))
    test_refs = _find_references(ROOT / "backend" / "tests", (".py",))

    if args.check:
        print(f"Backend source references ({len(backend_refs)}):")
        for rel, ln, txt in backend_refs:
            print(f"  {rel}:{ln}: {txt}")
        print(f"\nFrontend source references ({len(frontend_refs)}):")
        for rel, ln, txt in frontend_refs:
            print(f"  {rel}:{ln}: {txt}")
        print(f"\nBackend test references ({len(test_refs)}):")
        for rel, ln, txt in test_refs:
            print(f"  {rel}:{ln}: {txt}")
        return 0

    mode = "APPLY" if args.apply else "DRY-RUN (no files changed)"
    print(f"=== SENTINEL demo cleanup [{mode}] ===")

    backup_dir: Path | None = None
    if not args.no_backup:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_dir = ROOT / "backups" / f"demo-backup-{stamp}"

    steps: list[str] = []
    steps.extend(_disable_env_flags(args.apply))
    steps.extend(_hide_ui_demo_button(args.apply))
    steps.extend(_remove_dirs(DEMO_FIXTURE_DIRS, backup_dir, args.apply))

    if args.delete_demo_package:
        import_hits = [h for h in backend_refs if "sentinel.demo" in h[2]]
        if import_hits:
            print(f"\n[BLOCKED] Refusing to delete backend/sentinel/demo/: {len(import_hits)} import/reference(s) remain.")
            print("Run `python scripts/remove-demo.py --check` to list them, remove them first, then re-run.")
            return 1
        steps.extend(_remove_dirs([DEMO_PACKAGE_DIR], backup_dir, args.apply))

    for s in steps:
        print(f"  - {s}")

    if not args.apply:
        print("\nRe-run with --apply to make these changes.")
    else:
        print("\nDone. Next steps:")
        print("  1. Rebuild frontend:  cd frontend && npm run build")
        print("  2. Restart SENTINEL API and worker services.")
        print(
            f"  3. Optional full code removal: {len(backend_refs)} backend source ref(s), "
            f"{len(frontend_refs)} frontend ref(s), {len(test_refs)} backend test ref(s) remain "
            "(run with --check to list)."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
