"""Runs every test of the project with one command and says which ones passed.

    python3 tests/run_all.py                run everything
    python3 tests/run_all.py --backend      only the tests that need no browser
    python3 tests/run_all.py --browser      only the tests that open the website in Chrome
    python3 tests/run_all.py -k workspace   only tests whose name contains "workspace"
    python3 tests/run_all.py -x             stop at the first failure

Every test is a normal Python script that exits with an error when something is wrong, so a single one can also be run by
itself, for example `python3 tests/backend/bandwidth_test.py`.

What the tests need (none of them touch Discord, your real database or the internet):
    pip install -r requirements-dev.txt      mongomock for the database, Playwright for the browser tests
Chrome or Chromium is found on its own. Set CHROME_PATH to use a specific browser, or leave Chrome out and install
Playwright's own with `playwright install chromium`."""
import argparse
import importlib.util
import pathlib
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
TESTS = pathlib.Path(__file__).resolve().parent


def have(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


def collect(kind: str, needle: str):
    pattern = "backend/*_test.py" if kind == "backend" else "browser/*_shot.py"
    return sorted(p for p in TESTS.glob(pattern) if needle in p.stem)


def run_one(path: pathlib.Path, kind: str, timeout: int):
    # backend scripts run as they are; browser scripts run isolated so a stray local file can never replace a library
    cmd = [sys.executable] + (["-I"] if kind == "browser" else []) + [str(path)]
    started = time.time()
    try:
        done = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=timeout)
        output = (done.stdout or "") + (done.stderr or "")
        return done.returncode == 0, time.time() - started, output
    except subprocess.TimeoutExpired as e:
        partial = ((e.stdout or b"").decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or ""))
        return False, time.time() - started, f"Timed out after {timeout} seconds.\n{partial}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--backend", action="store_true", help="only the tests without a browser")
    ap.add_argument("--browser", action="store_true", help="only the tests with a browser")
    ap.add_argument("-k", default="", metavar="TEXT", help="only tests whose file name contains TEXT")
    ap.add_argument("-x", action="store_true", help="stop at the first failure")
    ap.add_argument("--timeout", type=int, default=300, help="seconds a single test may take (default 300)")
    args = ap.parse_args()

    kinds = [k for k, on in (("backend", args.backend or not args.browser), ("browser", args.browser or not args.backend)) if on]
    if "backend" in kinds and not have("mongomock"):
        print("The backend tests need mongomock: pip install -r requirements-dev.txt")
        return 2
    skipped = []
    if "browser" in kinds and not have("playwright"):
        skipped.append("browser (Playwright is not installed: pip install -r requirements-dev.txt)")
        kinds.remove("browser")

    results, failed = [], []
    for kind in kinds:
        for path in collect(kind, args.k):
            ok, secs, output = run_one(path, kind, args.timeout)
            results.append((kind, path.stem, ok, secs))
            print(f"{'PASS' if ok else 'FAIL'}  {kind:<7} {path.stem:<34} {secs:5.1f}s", flush=True)
            if not ok:
                failed.append((path.stem, output))
                if args.x:
                    break
        if args.x and failed:
            break

    for name, output in failed:
        tail = "\n".join(output.strip().splitlines()[-12:])
        print(f"\n---- {name} ----\n{tail}")
    for note in skipped:
        print(f"\nSkipped: {note}")
    total = len(results)
    print(f"\n{total - len(failed)} of {total} passed" + (f", {len(failed)} failed" if failed else "") + f" in {sum(r[3] for r in results):.0f}s.")
    return 1 if failed else (2 if not total else 0)


if __name__ == "__main__":
    sys.exit(main())
