"""Run every test_*.py file under tests/ and report a single combined exit code.

Usage::

    python -m tests.run_all
    python -m tests.run_all --verbose
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

# Force UTF-8 on stdout/stderr so the box-drawing characters below render on
# any console codepage. Windows consoles default to legacy codepages (e.g.
# cp874) that cannot encode U+2500, which would crash the runner before a
# single test runs. Pure output hygiene — no effect on test logic.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

ROOT = Path(__file__).parent


def discover() -> list[str]:
    """Find every test_*.py file and return their dotted module paths."""
    modules = []
    for path in sorted(ROOT.rglob("test_*.py")):
        rel = path.relative_to(ROOT.parent).with_suffix("")
        modules.append(".".join(rel.parts))
    return modules


def main() -> int:
    verbose = "--verbose" in sys.argv or "-v" in sys.argv
    modules = discover()
    if not modules:
        print("No test_*.py files found under tests/")
        return 0

    total_passes = 0
    total_fails = 0
    failed_modules = []

    print(f"Running {len(modules)} test files:\n")
    for mod_path in modules:
        print(f"── {mod_path} " + "─" * max(1, 60 - len(mod_path)))
        try:
            mod = importlib.import_module(mod_path)
        except Exception as exc:
            print(f"  [ERROR] import failed: {exc}")
            failed_modules.append(mod_path)
            total_fails += 1
            continue
        if not hasattr(mod, "main"):
            print(f"  [SKIP] no main() function")
            continue
        try:
            exit_code = mod.main()
        except Exception as exc:
            print(f"  [ERROR] {mod_path} raised {exc!r}")
            failed_modules.append(mod_path)
            total_fails += 1
            continue
        # Each module's TestRunner.finish() prints its own summary.
        # We tally based on exit_code (0 = all passed).
        if exit_code == 0:
            total_passes += 1
        else:
            total_fails += 1
            failed_modules.append(mod_path)
        print("")

    print("═" * 70)
    print(f"  {len(modules)} files run · {total_passes} passed · {total_fails} failed")
    if failed_modules:
        print("  Failed:")
        for m in failed_modules:
            print(f"    - {m}")
    return 0 if total_fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
