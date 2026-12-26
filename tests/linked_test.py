"""Real Git integration in disposable repositories. Never touches an existing checkout."""

import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "bloodwork"
if not CLI.is_file():
    CLI = CLI.with_name("bw")


def exercise(lab):
    repo = lab / "Repository with spaces"
    repo.mkdir()
    identity = "bw-test@example.invalid"
    env = dict(PATH=os.environ["PATH"], HOME=str(lab), GIT_CONFIG_GLOBAL="/dev/null",
               GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="Test", GIT_COMMITTER_NAME="Test",
               GIT_AUTHOR_EMAIL=identity, GIT_COMMITTER_EMAIL=identity,
               BUN_INSTALL_CACHE_DIR=str(lab / "cache"), PACKAGE_NAME="calc")

    def command(*args, cwd=repo, fail=False, override=None):
        p = subprocess.run(args, env={**env, **(override or {})}, cwd=cwd, timeout=100,
                           capture_output=True, text=True)
        assert bool(p.returncode) == fail, (args, p.returncode, p.stderr[-700:])
        return p.stdout.strip()

    def git(*args, cwd=repo):
        return command("git", *args, cwd=cwd)

    def bw(*args, **kwargs):
        return command(CLI, *args, **kwargs)

    git("init", "-q", "-b", "main")
    (repo / ".gitignore").write_text("node_modules/\n.env\n")
    (repo / "note").write_text("one\n")
    (repo / "package.json").write_text('{"name":"fixture"}')
    (repo / "input.test.ts").write_text(
        'import {test,expect} from "bun:test";test("dynamic",async()=>{'
        'const name=process.env.PACKAGE_NAME;expect((await import(name)).default).toBe(42)})')
    (repo / "script with spaces").write_text("#!/bin/sh\nexit 0\n")
    (repo / "script with spaces").chmod(0o755)
    (repo / "alias").symlink_to("note")
    git("add", ".")
    git("commit", "-qm", "initial fixture")
    base = git("rev-parse", "HEAD")
    (repo / "private").write_text("untracked")
    (repo / ".env").write_text("LOCAL=1")
    package = repo / "node_modules/calc"
    package.mkdir(parents=True)
    (package / "index.js").write_text("export default 42")
    (package / "package.json").write_text('{"name":"calc","main":"index.js"}')
    hook = repo / ".git/hooks/post-checkout"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text('#!/bin/sh\ntest -f note || exit 3\necho "$3" >> "$HOME/post-checkout"\n')
    hook.chmod(0o755)
    bw("new", "../escape", fail=True)
    bw("new", "bad", override={"GIT_INDEX_FILE": str(repo / ".git/index")}, fail=True)
    first = Path(bw("new", "first"))
    assert (lab / "post-checkout").read_text().splitlines() == ["1"]
    assert not (first / ".env").exists() and not (first / "private").exists()
    assert (first / "alias").is_symlink() and os.access(first / "script with spaces", os.X_OK)
    assert git("rev-parse", "--path-format=absolute", "--git-common-dir", cwd=first) == str(repo / ".git")
    assert git("branch", "--show-current", cwd=first) == "first"
    assert str(first) in bw("list")
    assert not git("status", "--porcelain", cwd=first)
    (first / "note").write_text("two\n")
    assert "note" in git("status", "--short", cwd=first)
    assert (repo / "note").read_text() == "one\n"
    git("add", "note", cwd=first)
    assert git("diff", "--cached", "--name-only", cwd=first) == "note"
    assert git("diff", "--cached", "--name-only") == ""
    bw("merge", "first", fail=True)
    bw("stack", "first", "child", fail=True)
    git("commit", "-qm", "agent change", cwd=first)
    assert git("rev-parse", "first") == git("rev-parse", "HEAD", cwd=first)
    assert git("rev-parse", "main") == base and "note" in bw("review", "first")
    child = Path(bw("stack", "first", "child"))
    assert git("rev-parse", "HEAD", cwd=child) == git("rev-parse", "first")
    assert (child / "note").read_text() == "two\n"
    (repo / "note").write_text("unfinished\n")
    second = Path(bw("new", "second"))
    assert (second / "note").read_text() == "one\n" and (repo / "note").read_text() == "unfinished\n"
    (repo / "note").write_text("one\n")
    bw("run", "first", "--", "bun", "test", "./input.test.ts")
    bw("merge", "first")
    assert (repo / "note").read_text() == "two\n"
    (second / "note").write_text("conflict\n")
    git("add", "note", cwd=second)
    git("commit", "-qm", "independent change", cwd=second)
    bw("merge", "second", fail=True)
    assert git("rev-parse", "main") == git("rev-parse", "first")
    assert git("rev-parse", "second") != git("rev-parse", "main")
    print("PASS Git branch visibility, hooks, same-size edits, private staging, stacking, dirty source, dynamic import and fast-forward protection", flush=True)
    store = lab / ".Repository with spaces.bloodwork"
    (store / ".copying").mkdir()
    (store / ".freezing/fs").mkdir(parents=True)
    bw("freeze")
    before = {p for p in store.iterdir() if p.is_dir()}
    bw("new", "MAIN", fail=True)
    assert {p for p in store.iterdir() if p.is_dir()} == before
    bw("run", "sleeper", "--", "sh", "-c", "echo changed >node_modules/calc/index.js; echo rest >note")
    sleeping = lab / ".Repository with spaces.bloodwork/sleeper/fs"
    assert not sleeping.is_mount()
    asleep = Path(bw("wake", "sleeper"))
    assert (asleep / "note").read_text() == "rest\n"
    assert (asleep / "node_modules/calc/index.js").read_text() == "changed\n"
    peer = Path(bw("new", "peer"))
    assert (peer / "node_modules/calc/index.js").read_text() == "export default 42"
    assert (peer / "note").read_text() == "two\n"
    assert git("rev-parse", "--path-format=absolute", "--git-common-dir", cwd=peer) == str(repo / ".git")
    assert (package / "index.js").read_text() == "export default 42"
    # Simulate interruption between the final file move and base publication.
    (store / "peer/base").rename(store / "peer/starting")
    (peer / "note").rename(store / "peer/fs/files/note")
    bw("recover", "peer", "--idle")
    assert (peer / "note").read_text() == "two\n"
    # A system process can hold the folder, or only its disk, for a moment.
    def disks():
        info = subprocess.check_output(["hdiutil", "info"], timeout=30, text=True)
        blocks = [b for b in info.split("=" * 20) if str(store / "sleeper/volume.") in b]
        return [line.split()[0] for b in blocks for line in b.splitlines() if line.startswith("/dev/")]

    for held in (asleep / "note", Path(disks()[0])):
        if not sleeping.is_mount():
            bw("wake", "sleeper")
            held = Path(disks()[0])
        holder = open(held, "rb")
        timer = threading.Timer(1.5, holder.close)
        timer.start()
        bw("sleep", "sleeper")
        timer.join()
        assert not sleeping.is_mount() and not disks()
    # A lasting hold fails without force. A later sleep finishes the eject.
    bw("wake", "sleeper")
    with open(disks()[0], "rb"):
        bw("sleep", "sleeper", fail=True)
        assert disks()
    bw("sleep", "sleeper")
    assert not disks()
    bw("sleep", "sleeper")
    assert (Path(bw("wake", "sleeper")) / "note").read_text() == "rest\n"
    bw("sleep", "sleeper")
    bw("sleep", "peer")
    bw("run", "sleeper", "--", "sh", "-c", "exit 7", fail=True)
    assert not sleeping.is_mount()
    assert git("rev-parse", "sleeper") == git("rev-parse", "main")
    print("PASS full frozen checkout, shared Git, private dependency, sleep, wake and detach on failure")


if __name__ == "__main__":
    if not __debug__ or not shutil.which("bun"):
        raise SystemExit("Requires assertions, Git and Bun on macOS")
    root = Path(tempfile.mkdtemp(dir=".")).resolve()
    try:
        exercise(root)
    finally:
        for folder in root.glob(".*.bloodwork/*/fs"):
            if folder.is_mount():
                subprocess.run(["hdiutil", "detach", folder], timeout=45, check=True)
        if str(root) not in subprocess.check_output(["/sbin/mount"], timeout=10, text=True):
            shutil.rmtree(root)
