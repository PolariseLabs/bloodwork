"""Run with python3 integration_test.py beside a built bloodwork binary on macOS."""

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "bloodwork"


def run(*args, code=0):
    result = subprocess.run([CLI, *args], capture_output=True, text=True, timeout=90)
    assert result.returncode == code, (args, result.returncode, result.stderr)
    return result.stdout.strip()


def scratch_test(store, agent, temp):
    # A long-running verification must release its lock once it has its own disk.
    ready, finish = temp / "ready", temp / "finish"
    command = [
        CLI, "check", store, "api", "--", "/bin/sh", "-ec",
        'test "$(cat module)" = api; echo output > product; touch "$1"; '
        'while ! test -f "$2"; do sleep 0.1; done; test "$(cat module)" = api',
        "test", ready, finish,
    ]
    child = subprocess.Popen(command)
    try:
        for _ in range(300):
            if ready.exists() or child.poll() is not None:
                break
            time.sleep(0.1)
        assert ready.exists()
        assert Path(run("resume", store, "api")) == agent
        assert not (agent / "product").exists()
        (agent / "module").write_text("later edit")
    finally:
        finish.touch()
        assert child.wait(timeout=60) == 0
    assert not list(store.glob(".check-*"))


def exercise(temp, store):
    src = temp / "project files"
    (src / "node_modules").mkdir(parents=True)
    (src / "module").write_text("base")
    (src / "node_modules/dep").write_text("original")
    (src / "node_modules/link").symlink_to("../module")
    for name in (".git", ".env.local", ".npmrc", ".netrc"):
        (src / name).write_text("omitted")
    run("prepare", src, store)
    a = Path(run("start", store, "api"))
    b = Path(run("start", store, "web"))
    assert all(not (a / n).exists() for n in (".git", ".env.local", ".npmrc", ".netrc"))
    assert (a / "node_modules/link").read_text() == "base"
    run("start", store, "api", code=1)
    run("start", store, "../escape", code=1)
    run("stack", store, "api", "too-early", code=1)
    (a / "module").write_text("api")
    (a / "node_modules/dep").write_text("private")
    (b / "page").write_bytes(b"\x00\xff")
    assert (b / "module").read_text() == "base"
    assert (b / "node_modules/dep").read_text() == "original"
    bundles = [temp / label for label in ("first", "second", "followup")]
    run("export", store, "api", bundles[0])
    run("export", store, "web", bundles[1])
    run("pause", store, "api")
    assert "api\tpaused" in run("list", store)
    child = Path(run("stack", store, "api", "followup"))
    assert (child / "module").read_text() == "api"
    (child / "module").write_text("followup")
    run("check", store, "api", "--", "/bin/sh", "-c", "touch failure; exit 7", code=7)
    run("check", store, "api", "--", "/missing/program", code=1)
    assert not list(store.glob(".check-*"))
    scratch_test(store, a, temp)
    assert not (a / "failure").exists()
    run("drop", store, "api", "--discard", code=1)
    run("pause", store, "api")
    run("drop", store, "api", code=1)
    run("drop", store, "base", "--discard", code=1)
    guard = store / "api/fs/unexpected"
    guard.write_text("retain")
    run("drop", store, "api", "--discard", code=1)
    assert guard.read_text() == "retain"
    guard.unlink()
    run("drop", store, "api", "--discard")
    assert not (store / "api").exists()
    run("export", store, "followup", bundles[2], "module")
    assert (bundles[2] / "before/module").read_text() == "api"
    assert not list(store.glob(".reference-*"))
    target = Path(run("start", store, "combined"))
    run("plan", bundles[2], target, code=1)
    for bundle in bundles:
        assert run("plan", bundle, target)
        run("apply", bundle, target)
    assert (target / "module").read_text() == "followup"
    assert (target / "page").read_bytes() == b"\x00\xff"
    assert (target / "node_modules/dep").read_text() == "original"
    assert (src / "module").read_text() == "base"
    run("apply", bundles[0], target, code=1)
    assert (target / "module").read_text() == "followup"


def main():
    if sys.platform != "darwin" or not __debug__:
        raise SystemExit("Run on macOS with assertions enabled.")
    temp = Path(tempfile.mkdtemp(prefix="bloodwork-test-", dir=".")).resolve()
    store = temp / "test store"
    try:
        exercise(temp, store)
        print("PASS: independent edits, stacked exports, conflicts and disposable builds")
    finally:
        for mount in store.glob("*/fs"):
            if os.path.ismount(mount):
                subprocess.run(["hdiutil", "detach", mount], check=True, timeout=90,
                               capture_output=True)
        if not any(os.path.ismount(p) for p in store.glob("*/fs")):
            shutil.rmtree(temp)


if __name__ == "__main__":
    main()
