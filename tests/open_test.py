"""Exercise a local checkout snapshot with isolated GitButler configuration."""

import errno
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "bloodwork"


def run(*args, ok=True):
    task = subprocess.run([CLI, *args], timeout=300, text=True, capture_output=True)
    assert (task.returncode == 0) == ok, (args, task.stderr)
    return task.stdout.strip()


def diff(root, home):
    process = subprocess.run(
        ["but", "-C", root, "diff", "--json"], capture_output=True, timeout=120,
        env={"HOME": str(home), "PATH": os.environ["PATH"],
             "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"},
    )
    assert process.returncode == 0, process.stderr[:300]
    return process.stdout


def exercise(source, lab):
    store = lab / "sessions"
    home = lab / "home"
    home.mkdir()
    run("open", source, store, "../bad", ok=False)
    a = Path(run("open", source, store, "service"))
    b = Path(run("open", source, store, "client"))
    assert a.is_dir() and b.is_dir() and a != b
    marker = "bloodwork-test-untracked.txt"
    assert not (source / marker).exists() and not (a / marker).exists()
    for workspace in (a, b):
        for name in ("HEAD", "index"):
            original = source / ".git" / name
            duplicate = workspace / ".git" / name
            assert not original.samefile(duplicate)
            assert original.read_bytes() == duplicate.read_bytes()
        assert not (workspace / ".git/config").exists()
        assert not (workspace / ".git/hooks").exists()
    (a / marker).write_text("first work item\n")
    assert Path(run("open", source, store, "service")) == a
    assert (a / marker).read_text() == "first work item\n"
    assert not (b / marker).exists() and not (source / marker).exists()
    assert marker.encode() in diff(a, home)
    assert marker.encode() not in diff(b, home)
    child = Path(run("stack", store, "service", "followup"))
    assert (child / ".git/index").is_file()
    (child / marker).write_text("follow-up\n")
    bundle = lab / "handoff"
    run("export", store, "followup", bundle, marker)
    assert (bundle / "before" / marker).read_text() == "first work item\n"
    run("plan", bundle, b, ok=False)
    run("plan", bundle, a)
    run("open", b, store, "wrong", ok=False)
    warm = lab / "warm"
    run("reserve", source, warm, "1")
    warmed = Path(run("open", source, warm, "review"))
    assert Path(run("open", source, warm, "review")) == warmed
    assert (warmed / ".git/index").read_bytes() == (source / ".git/index").read_bytes()
    assert marker.encode() not in diff(warmed, home)
    assert "0 available" in run("list", warm)
    print("PASS: GitButler sees a private change, reopen preserves it, stack exports only the follow-up")


if __name__ == "__main__":
    if len(sys.argv) != 2 or not __debug__ or not shutil.which("but"):
        raise SystemExit("Pass one trusted, idle, ordinary checkout with a local index. Requires but.")
    project = Path(sys.argv[1]).resolve()
    if Path.cwd().is_relative_to(project):
        raise SystemExit("Run from a scratch directory outside the checkout")
    folder = Path(tempfile.mkdtemp(dir=".")).resolve()
    try:
        exercise(project, folder)
    finally:
        # GitButler may still be writing settings to the disposable HOME.
        for attempt in range(4):
            try:
                shutil.rmtree(folder)
                break
            except OSError as error:
                if error.errno != errno.ENOTEMPTY or attempt == 3:
                    raise
                time.sleep(0.25)
