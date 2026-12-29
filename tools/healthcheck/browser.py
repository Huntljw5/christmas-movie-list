"""Headless browser checks, run inside a bubblewrap sandbox with no network.

The sandbox gets a read-only view of the filesystem, a private network namespace
(loopback only), and a private /tmp. Chrome keeps its own sandbox enabled.
If bubblewrap, Node, puppeteer-core or Chrome is missing, the checks are reported
as FAIL rather than silently skipped, because rendered routes were requested.
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "browser_checks.cjs"


def _deps_path():
    candidates = [os.environ.get("HEALTHCHECK_NODE_PATH", ""), "/tmp/cml-privacy-deps/node_modules"]
    for c in candidates:
        if c and (Path(c) / "puppeteer-core").is_dir():
            return str(Path(c).resolve())
    return None


def run_browser(root, count_js=None):
    """Return (rows, note). Rows are (status, category, detail)."""
    missing = [name for name, ok in (
        ("bwrap", shutil.which("bwrap")),
        ("node", shutil.which("node")),
        ("puppeteer-core", _deps_path()),
        ("chrome", shutil.which(os.environ.get("CHROME_PATH", "/usr/bin/google-chrome")) or Path(os.environ.get("CHROME_PATH", "/usr/bin/google-chrome")).exists()),
        ("browser_checks.cjs", SCRIPT.is_file()),
    ) if not ok]
    if missing:
        return [("FAIL", "browser", "browser checks requested but unavailable: missing " + ", ".join(missing))], "unavailable"
    deps = _deps_path()
    root = Path(root).resolve()
    with tempfile.TemporaryDirectory(prefix="healthcheck-browser-") as tmp:
        cmd = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc",
               "--bind", tmp, "/tmp", "--dir", "/tmp/deps", "--ro-bind", deps, "/tmp/deps/node_modules",
               "--unshare-user", "--unshare-net", "--unshare-pid", "--die-with-parent",
               "--setenv", "TMPDIR", "/tmp", "--setenv", "NODE_PATH", "/tmp/deps/node_modules",
               "--setenv", "CHROME_PATH", os.environ.get("CHROME_PATH", "/usr/bin/google-chrome"),
               "--chdir", str(HERE), "--",
               "node", str(SCRIPT), "--root", str(root)]
        if count_js:
            cmd += ["--count-js", str(Path(count_js).resolve())]
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin")}
        try:
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  timeout=900, env=env, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return [("FAIL", "browser", f"confined browser run failed: {exc}")], "failed"
    try:
        payload = json.loads(proc.stdout.decode("utf-8", "replace"))
    except (ValueError, IndexError):
        err = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        return [("FAIL", "browser", "confined browser produced no result: " + (err[-1][:200] if err else f"exit {proc.returncode}"))], "failed"
    if payload.get("error"):
        return [("FAIL", "browser", "confined browser error: " + str(payload["error"]).splitlines()[0][:200])], "failed"
    rows = []
    for item in payload.get("results", []):
        rows.append((item["status"], item["check"], item["detail"]))
    if not rows:
        rows.append(("FAIL", "browser", "confined browser returned no checks"))
    note = f"{payload.get('browser')}; chrome sandbox {'on' if payload.get('sandbox') else 'OFF'}; bwrap network namespace"
    rows.insert(0, ("PASS", "browser", "confined headless run: " + note))
    return rows, note
