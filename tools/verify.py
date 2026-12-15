"""Run the same checks locally and in CI. Browser suites need a server on port 8123."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
BROWSER_ONLY = {"test_font_bounds_browser", "test_browser_keyboard"}


def run(*args, **options):
    print("+", *args, flush=True)
    subprocess.run(args, cwd=ROOT, check=True, **options)


def verify_source():
    run(sys.executable, "tools/sync_keyboards.py", "--verify")
    run(sys.executable, "-m", "unittest", "discover", "-s", "qa", "-p", "test_*.py",
        env={**os.environ, "PYTHONPATH": str(ROOT / "core")})
    for path in sorted((ROOT / "web").rglob("*")):
        if path.suffix in {".js", ".mjs"} and "pyodide" not in path.parts:
            run("node", "--check", path.relative_to(ROOT))
    run("node", "--check", "worker.mjs")
    for path in sorted((ROOT / "tools").glob("test_*.mjs")):
        run("node", path.relative_to(ROOT))


def suites(engine):
    for path in sorted((ROOT / "qa").glob("test_*.mjs")):
        source = path.read_text(encoding="utf-8")
        browser = "from 'playwright'" in source or 'from "playwright"' in source
        if bool(engine) != browser:
            continue
        if engine == "webkit" and path.stem in BROWSER_ONLY:
            continue
        yield path.relative_to(ROOT)


def verify_suites(engine):
    failed = []
    cases = list(suites(engine))
    if not cases:
        raise SystemExit("No matching test scripts")
    for script in cases:
        try:
            run("node", script, timeout=360 if engine else 90,
                env={**os.environ, "MDWNFR_QA_ENGINES": engine or ""})
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            print(f"FAILED {script} {error}", flush=True)
            failed.append(script)
    print(f"{engine or 'Node'}: {len(cases)-len(failed)}/{len(cases)} scripts passed")
    if failed:
        raise SystemExit("Failed: " + ", ".join(map(str, failed)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", choices=("source", "bundle", "chromium", "webkit", "local"),
                        default="local", nargs="?")
    group = parser.parse_args().group
    if group in {"source", "local"}:
        verify_source()
    if group in {"bundle", "local"}:
        run(sys.executable, "tools/build_static.py")
        run(sys.executable, "tools/check_release.py")
        verify_suites(None)
    if group in {"chromium", "webkit"}:
        verify_suites(group)
