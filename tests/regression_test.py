"""Real worktrees and package managers in throwaway offline repositories."""
import json
from pathlib import Path
import subprocess
import os
import signal
import tempfile
import time
from pressure_test import CLI, Fixture


def launches(f):
    from concurrent.futures import ThreadPoolExecutor
    # Refreshing Git status on this source would rewrite the shared index.
    source = f.repo / "build.js"
    source.write_bytes(source.read_bytes())
    index = f.repo / ".git/index"
    before = index.stat()
    lock = f.repo / ".git/index.lock"
    lock.touch()
    f.bw("new", "blocked", ok=False)
    assert lock.is_file()
    lock.unlink()
    with ThreadPoolExecutor(10) as pool:
        roots = list(pool.map(f.new, [f"job{i}" for i in range(10)]))
    assert len(set(roots)) == 10
    assert all((root / "build.js").read_bytes() == source.read_bytes() for root in roots)
    assert index.stat().st_ino == before.st_ino and index.stat().st_mtime_ns == before.st_mtime_ns


def clean_checkout(f):
    src = f.repo / "src"
    src.mkdir()
    (src / "file").write_text("first")
    (src / "run").write_text("#!/bin/sh\nexit 0\n")
    (src / "run").chmod(0o755)
    f.call("git", "add", "src")
    f.call("git", "commit", "-qm", "nested files")
    (src / "local").write_text("private")
    (src / "node_modules").mkdir()
    (f.repo / ".env").write_text("private")
    index = f.repo / ".git/index"
    original = index.read_bytes()
    root = f.new("clean")
    assert os.access(root / "src/run", os.X_OK)
    assert not any((root / path).exists() for path in (".env", "src/local", "src/node_modules"))
    assert set((root.parent / "modules").read_bytes().split(b"\0")) == {
        b"", b"node_modules", b"src/node_modules"}
    assert not f.call("git", "status", "--porcelain", cwd=root).stdout
    (root / "src/file").write_text("other")
    assert f.call("git", "diff", "--name-only", cwd=root).stdout == "src/file\n"
    f.call("git", "add", "src/file", cwd=root)
    assert f.call("git", "diff", "--cached", "--name-only", cwd=root).stdout == "src/file\n"
    assert index.read_bytes() == original and (src / "file").read_text() == "first"
    f.call("git", "fsck", "--no-dangling", cwd=root)
    marker = root.parent / "base"
    saved = marker.read_bytes()
    marker.write_bytes(b"partial")
    f.bw("run", "clean", "--", "touch", "ran", ok=False)
    assert not (root / "ran").exists()
    marker.write_bytes(saved)
    (root.parent / "modules").unlink()
    f.bw("run", "clean", "--", "touch", "ran", ok=False)
    assert not (root / "ran").exists()
    f.call("git", "branch", "preserve", "HEAD~1")
    f.call("git", "pack-refs", "--all")
    f.bw("new", "preserve", ok=False)
    assert f.call("git", "rev-parse", "preserve").stdout == f.call("git", "rev-parse", "HEAD~1").stdout
    assert (f.new("packed") / "src/file").read_text() == "first"
    (src / "file").write_text("local")
    f.call("git", "add", "src/file")
    assert (f.new("staged") / "src/file").read_text() == "first"


def checkout_hook(f):
    # Git versions with config-based hooks can run them without any hook file.
    f.call("git", "config", "hook.example.event", "post-checkout")
    f.call("git", "config", "hook.example.command", "echo ran >> configured && true")
    f.call("git", "hook", "run", "--ignore-missing", "post-checkout", "--", "a", "b", "1")
    configured = f.new("configured")
    if (f.repo / "configured").exists():
        assert (configured / "configured").read_text() == "ran\n"
    f.call("git", "config", "--remove-section", "hook.example")
    folder = f.repo / ".githooks"
    folder.mkdir()
    hook = folder / "post-checkout"
    hook.write_text('#!/bin/sh\nset -e\ntest -f build.js\ngit diff --exit-code\necho "$@" >> hook-output\n')
    hook.chmod(0o755)
    f.call("git", "config", "core.hooksPath", ".githooks")
    f.call("git", "add", ".githooks")
    f.call("git", "commit", "-qm", "custom checkout hook")
    head = f.call("git", "rev-parse", "HEAD").stdout.strip()
    root = f.new("hook")
    assert (root / "hook-output").read_text() == f"{'0' * len(head)} {head} 1\n"
    assert not (f.repo / "hook-output").exists()


def unusual_base(f):
    folder = f.repo / "src"
    folder.mkdir()
    (folder / "tracked").write_text("kept")
    f.call("git", "add", "src")
    f.call("git", "commit", "-qm", "tracked directory")
    moved = f.lab / "moved"
    folder.rename(moved)
    folder.symlink_to(moved)
    root = f.new("ordinary")
    assert not (root / "src").is_symlink() and (root / "src/tracked").read_text() == "kept"
    folder.unlink()
    moved.rename(folder)
    f.call("git", "switch", "--orphan", "empty")
    assert f.new("ordinary") == root
    f.bw("review", "ordinary")
    f.bw("view", "ordinary", "--", "true")
    f.bw("new", "unborn", ok=False)


def stacks(f):
    f.new("parent")
    child = Path(f.bw("stack", "parent", "child").stdout.strip())
    f.bw("ready", "child")
    dep = "node_modules/dep0/index.js"
    assert (child / dep).read_text() == "export default 1"
    (child / dep).write_text("export default 3")
    assert (f.repo / dep).read_text() == "export default 1"
    f.call("git", "update-index", "--assume-unchanged", "build.js")
    (f.repo / "build.js").write_text("private")
    f.bw("new", "hidden", ok=False)
    assert not (f.store / "hidden").exists()
    f.call("git", "update-index", "--no-assume-unchanged", "build.js")
    assert (f.new("dirty") / "build.js").read_text() != "private"
    f.call("git", "switch", "-c", "renamed", cwd=child)
    f.bw("run", "child", "--", "true", ok=False)
    f.bw("stack", "child", "other", ok=False)


def drift(f):
    root = f.new("installed")
    assert "creating shared" in f.build("installed")
    assert "reused installed" in f.build("installed")
    (f.repo / "node_modules/dep0/index.js").write_text("export default 2")
    assert "creating shared" in f.build("installed")
    assert (root / "observed").read_text() == "2"
    (root / "package-lock.json").write_text("{}")
    f.bw("ready", "installed", ok=False)
    assert not (root / "node_modules").exists()
    f.bw("view", "installed", "--", "true", ok=False)
    (root / "package-lock.json").unlink()
    (f.repo / "yarn.lock").touch()
    f.bw("ready", "installed", ok=False)


def recovery(f):
    root = f.new("test")
    def interrupt():
        marker = root / "started"
        child = subprocess.Popen([CLI, "view", "test", "--", "sh", "-c", "echo $$ > started; exec sleep 20"],
                                 cwd=f.repo, env=f.env, start_new_session=True)
        try:
            until = time.monotonic() + 10
            while not marker.exists():
                assert time.monotonic() < until and child.poll() is None
                time.sleep(.01)
            f.bw("recover", "test", "--idle", ok=False)
        finally:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=5)
            # Blood runs the foreground command in its own process group.
            if marker.exists() and marker.read_text().strip():
                try:
                    os.kill(int(marker.read_text()), signal.SIGKILL)
                except ProcessLookupError:
                    pass
        marker.unlink()
    interrupt()
    f.bw("new", "test", ok=False)
    f.bw("recover", "test", ok=False)
    f.call("git", "switch", "--detach", cwd=root)
    f.bw("recover", "test", "--idle")
    f.bw("usage", "test")
    f.call("git", "switch", "test", cwd=root)
    assert not (root / "node_modules").exists()
    assert len(list(root.parent.glob(".interrupted-*"))) == 1
    f.bw("view", "test", "--", "true")
    interrupt()
    deps = root / "node_modules"
    deps.rename(root / "original")
    deps.mkdir()
    (deps / "mine").write_text("keep")
    f.bw("recover", "test", "--idle", ok=False)
    assert (deps / "mine").read_text() == "keep"
    assert (root.parent / ".borrow").exists()


def managers(f):
    # Real isolated Bun workspace, including executable and workspace links.
    for name in ["lib", "app"]:
        folder = f.repo / name
        folder.mkdir()
        config = dict(name=name, version="1.0.0", main="index.js")
        if name == "app":
            config["dependencies"] = {"lib":"workspace:*"}
        (folder / "package.json").write_text(json.dumps(config))
        (folder / "index.js").write_text("export default 1")
    (f.repo / "package.json").write_text(json.dumps(dict(name="fixture", workspaces=["app", "lib"],
        scripts=dict(build="bun app/check.js"))))
    (f.repo / "app/check.js").write_text("import v from 'lib';if(v!==9) throw Error(String(v))")
    f.call("bun", "install", "--offline", "--linker", "isolated")
    f.call("git", "add", ".")
    f.call("git", "commit", "-qm", "installed")
    root = f.new("test")
    (root / "lib/index.js").write_text("export default 9")
    f.bw("view", "test", "--", "bun", "--no-install", "app/check.js")
    f.build("test")
    f.bw("ready", "test")
    f.call("bun", "--no-install", "app/check.js", cwd=root)
    assert (f.repo / "lib/index.js").read_text() == "export default 1"


def node(f):
    (f.repo / "node_modules/dep0/index.js").write_text("module.exports = 7")
    root = f.new("node")
    code = "if(require('dep0')!==7)process.exit(3)"
    f.bw("view", "node", "--", "node", "-e", code)
    (root / "package.json").write_text(json.dumps({"name":"demo","scripts":{"build":f'node -e "{code}"'}}))
    # A regular dependency tree can be cloned directly without a planner.
    tools = f.lab / "tools"
    tools.mkdir()
    (tools / "bun").write_text("#!/bin/sh\nexit 81\n")
    (tools / "bun").chmod(0o755)
    original = f.env["PATH"]
    f.env["PATH"] = str(tools) + ":" + original
    f.bw("view", "node", "--", "npm", "run", "build")
    f.env["PATH"] = original
    # Filtered paths still require validation on the cold path.
    (f.repo / "node_modules/dep0/.env").write_text("local")
    f.bw("view", "node", "--", "npm", "run", "build")
    assert not (f.store / ".installed/project/node_modules/dep0/.env").exists()
    assert not (root / "node_modules").exists()
    f.bw("run", "node", "--", "node", "-e", code)
    assert (root / "node_modules/dep0").is_dir()


def npm_install(f):
    # npm produces the lockfile itself. Changing it in one branch must
    # neither reload the old dependencies nor change either sibling.
    f.call("npm", "install", "--offline", "--ignore-scripts")
    f.call("git", "add", "package-lock.json")
    f.call("git", "commit", "-qm", "npm lock")
    root = f.new("private")
    original = (f.repo / "package-lock.json").read_bytes()
    (root / "package-lock.json").unlink()
    f.bw("run", "private", "--", "npm", "install", "--offline", "--ignore-scripts")
    assert (root / "package-lock.json").is_file()
    assert (f.repo / "package-lock.json").read_bytes() == original
    f.bw("ready", "private")
    assert (f.new("sibling") / "package-lock.json").read_bytes() == original


def git_edges(f):
    for args in [("new",), ("view",), ("run", "bad", "--"), ("stack",), ("new", "-b"), ("new", "../escape")]:
        assert f.bw(*args, ok=False).returncode in (1, 2)
    assert not list(f.store.glob("*/project"))
    (f.repo / "bad").symlink_to("../escape")
    (f.lab / "escape").write_text("original")
    f.call("git", "add", "bad")
    f.call("git", "commit", "-qm", "external link")
    f.bw("new", "link", ok=False)
    (f.repo / "build.js").write_text("dirty")
    f.bw("new", "link", ok=False)
    assert not (f.store / "link").exists()
    sha = f.lab / "sha"
    sha.mkdir()
    f.call("git", "init", "-b", "main", "--object-format=sha256", cwd=sha)
    (sha / "source").write_text("hello")
    f.call("git", "add", ".", cwd=sha)
    f.call("git", "commit", "-qm", "init", cwd=sha)
    root = Path(f.bw("new", "sha", cwd=sha).stdout.strip())
    assert f.call("git", "status", "--porcelain", cwd=root).stdout == ""
    (root / "source").write_text("world")
    assert "source" in f.bw("review", "sha", cwd=sha).stdout
    assert (sha / "source").read_text() == "hello"


def git_only(f):
    # No installed packages, no Bun on PATH, Git v4 index fallback.
    import shutil
    shutil.rmtree(f.repo / "node_modules")
    f.env["PATH"] = "/usr/bin:/bin"
    f.call("git", "update-index", "--index-version=4")
    root = f.new("plain")
    assert not f.call("git", "status", "--porcelain", cwd=root).stdout
    f.bw("run", "plain", "--", "sh", "-c", "echo hi >out")
    assert (root / "out").read_text().strip() == "hi" and not (f.repo / "out").exists()


def interrupted_load(f):
    # A filtered child forces per-package clones under .bun. Kill the
    # publisher mid-copy, then verify that a retry repairs the entire tree.
    store = f.lab / "legacy"
    modules = f.repo / "node_modules/.bun"
    modules.mkdir()
    (modules / ".npmrc").write_text("private")
    expected = {f"pkg-{n}" for n in range(512)}
    for name in expected:
        (modules / name).mkdir()
        (modules / name / "entry").write_text(name)
    project = Path(f.bw("open", f.repo, store, "work").stdout.strip())
    slot = project.parent
    (project / "node_modules/mine").mkdir(parents=True)
    (project / "node_modules/mine/local").write_text("keep")
    proc = subprocess.Popen([CLI, "ready", f.repo, store, "work"], cwd=f.repo, env=f.env)
    try:
        staged = slot / ".hydrating/files/node_modules/.bun"
        deadline = time.monotonic() + 20
        while not staged.exists() or not any(staged.iterdir()):
            assert proc.poll() is None and time.monotonic() < deadline
            time.sleep(.001)
        proc.kill()
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=10)
    dest = project / "node_modules/.bun"
    assert not dest.exists() and not (slot / "complete").exists()
    f.bw("ready", f.repo, store, "work")
    assert {p.name for p in dest.iterdir()} == expected
    assert all((dest / name / "entry").read_text() == name for name in expected)
    assert (project / "node_modules/mine/local").read_text() == "keep"
    assert (slot / "complete").is_file() and not (slot / ".hydrating").exists()


def explicit_lock(f):
    store = f.lab / "legacy"
    project = Path(f.bw("open", f.repo, store, "work").stdout.strip())
    (store / ".creating-stale").mkdir()
    (store / ".creating-stale/keep").write_text("interrupted")
    f.bw("open", f.repo, store, "stale")
    assert next(store.glob(".interrupted-*/keep")).read_text() == "interrupted"
    cache = project / ".turbo/cache"
    cache.mkdir(parents=True)
    (cache / "keep").write_text("active")
    active = subprocess.Popen([CLI, "run", f.repo, store, "work", "--", "sh", "-ec",
        "touch started; for i in {1..200}; do test ! -f release || exit 0; sleep .1; done; exit 1"],
        cwd=f.repo, env=f.env)
    try:
        deadline = time.monotonic() + 15
        while not (project / "started").exists():
            assert active.poll() is None and time.monotonic() < deadline
            time.sleep(.02)
        for verb, arg in [("stack", "child"), ("cool", "--discard-caches"), ("export", f.lab / "bundle")]:
            f.bw(verb, store, "work", arg, ok=False)
        assert (cache / "keep").read_text() == "active"
    finally:
        (project / "release").touch()
        assert active.wait(timeout=30) == 0
    f.bw("cool", store, "work", "--discard-caches")
    assert not cache.exists()


def lifecycle(f):
    from concurrent.futures import ThreadPoolExecutor
    root = f.new("parent")
    with ThreadPoolExecutor(4) as jobs:
        children = list(jobs.map(lambda i: f.bw("stack", "parent", f"child{i}").stdout.strip(), range(4)))
    assert len(set(children)) == 4
    f.call("git", "worktree", "remove", children[0])
    f.call("git", "branch", "-d", "child0")
    assert f.new("child0") == Path(children[0])
    incomplete = f.store / "interrupted"
    incomplete.mkdir()
    (incomplete / "keep").write_text("ok")
    assert f.new("interrupted").exists()
    assert next(f.store.glob(".interrupted-*/keep")).read_text() == "ok"
    (root.parent / "base").rename(root.parent / "starting")
    (root / "build.js").rename(root.parent / "files/build.js")
    index = Path(f.call("git", "rev-parse", "--path-format=absolute", "--git-path",
                        "index", cwd=root).stdout.strip())
    (root / "mine").write_text("private")
    f.call("git", "add", "mine", cwd=root)
    f.bw("recover", "parent", "--idle", ok=False)
    assert f.call("git", "show", ":mine", cwd=root).stdout == "private"
    f.call("git", "restore", "--staged", "mine", cwd=root)
    index.unlink()
    lock = index.with_suffix(".lock")
    lock.touch()
    f.bw("recover", "parent", "--idle", ok=False)
    assert not index.exists() and lock.exists()
    lock.unlink()
    f.bw("recover", "parent", "--idle")
    assert index.is_file() and (root / "mine").read_text() == "private"
    assert f.call("git", "status", "--porcelain", cwd=root).stdout == "?? mine\n"
    assert (root / "build.js").read_bytes() == (f.repo / "build.js").read_bytes()
    f.build("parent")
    (f.repo / "note").write_text("source only")
    f.call("git", "add", "note")
    f.call("git", "commit", "-qm", "source only")
    assert "reused installed tree" in f.build("newbase")
    f.bw("ready", "parent")
    (root / "yarn.lock").touch()
    assert "lockfile changed" in f.bw("ready", "parent").stderr


def self_dependency(f):
    # npm install with a file:. dependency, as used by ESLint.
    modules = f.repo / "node_modules"
    (modules / "demo").symlink_to("..")
    root = f.new("self")
    (root / "private").write_text("agent")
    check = ("const fs=require('fs');if(fs.realpathSync('node_modules/demo')!==process.cwd()"
             "||fs.readFileSync('node_modules/demo/private','utf8')!=='agent')process.exit(2)")
    f.bw("view", "self", "--", "node", "-e", check)
    assert not (root / "node_modules").exists()
    (root / "package.json").write_text(json.dumps({"scripts": {"build": f'node -e "{check}"'}}))
    f.build("self")
    f.bw("ready", "self")
    assert (root / "node_modules/demo").resolve() == root
    assert not (f.repo / "private").exists()
    (modules / "demo").unlink()
    (modules / "demo").symlink_to("../..")
    f.bw("view", "escape", "--", "true", ok=False)
    f.bw("ready", "escape", ok=False)


def executable_links(f):
    modules = f.repo / "node_modules"
    folder = modules / ".bin"
    folder.mkdir()
    exe = folder / "command"
    exe.symlink_to("../dep0/index.js")
    # A flat npm install with ordinary executable links needs no Bun planner.
    import shutil
    npm = Path(shutil.which("npm"))
    node = Path(shutil.which("node"))
    tools = f.lab / "tools"
    tools.mkdir()
    (tools / "npm").symlink_to(npm)
    (tools / "node").symlink_to(node)
    f.env["PATH"] = str(tools) + ":/usr/bin:/bin"
    root = f.new("flat")
    (root / "package.json").write_text(json.dumps({"scripts": {
        "build": "test -L node_modules/.bin/command && cat node_modules/.bin/command > observed"}}))
    f.bw("view", "flat", "--", "npm", "run", "build")
    assert (root / "observed").read_text() == "export default 1"
    assert not (root / "node_modules").exists()
    exe.unlink()
    exe.symlink_to("../../..")
    f.env["PATH"] = os.environ["PATH"]
    f.bw("view", "flat", "--", "npm", "run", "build", ok=False)


def batches(f):
    from concurrent.futures import ThreadPoolExecutor
    (f.repo / "package-lock.json").write_text("{}")
    f.call("git", "add", "package-lock.json")
    f.call("git", "commit", "-qm", "lock")
    root = f.new("batch")
    def batch(*args, ok=True):
        return f.bw("batch", "batch", "--warm", "--", *args, ok=ok)
    payload = 'two words $(touch escaped) "a"'
    first = 'test -L node_modules && printf "%s" "$1" > value && stat -f %i node_modules > inode'
    last = 'test "$(cat inode)" = "$(stat -f %i node_modules)" && cat value'
    result = batch("sh", "-ec", first, "arg", payload, ":::", "sh", "-ec", last)
    assert result.stdout == payload and result.stderr.count("read-only link") == 1
    assert not (root / "escaped").exists() and not os.path.lexists(root / "node_modules")
    assert f.bw("view", "batch", "--", "printf", "%s", ":::").stdout == ":::"
    f.bw("batch", "batch", "--tree", "--", "test", "-d", "node_modules",
         ":::", "test", "!", "-L", "node_modules")
    for tail in [[], [":::", "true"], ["npm", "install"], ["bun", "add", "x"]]:
        batch("touch", "never", ":::", *tail, ok=False)
    assert batch("true", ":::", "sh", "-c", "exit 27", ":::", "touch", "never", ok=False).returncode == 27
    batch("true", ":::", "sh", "-c", "echo no >> node_modules/dep0/index.js", ok=False)
    assert (f.repo / "node_modules/dep0/index.js").read_text() == "export default 1"
    batch("sh", "-c", "echo drift > package-lock.json", ":::", "touch", "never", ok=False)
    assert not (root / "never").exists()
    assert not os.path.lexists(root / "node_modules") and not (root.parent / ".borrow").exists()
    (root / "package-lock.json").write_text("{}")
    with ThreadPoolExecutor(1) as pool:
        running = pool.submit(batch, "touch", "started", ":::", "sh", "-c",
                              "until test -f release; do sleep .02; done")
        try:
            until = time.monotonic() + 10
            while not (root / "started").exists():
                assert time.monotonic() < until and not running.done()
                time.sleep(.01)
            assert "busy" in f.bw("view", "batch", "--", "true", ok=False).stderr
        finally:
            (root / "release").touch()
        running.result(timeout=15)
    assert not os.path.lexists(root / "node_modules")


def partitioned_layout(f):
    modules = f.repo / "node_modules"
    for i in range(64):
        for j in range(20):
            (modules / f"pkg{i}/lib/dir{j}").mkdir(parents=True)
    (f.repo / "package-lock.json").write_text("{}")
    f.call("git", "add", "package-lock.json")
    f.call("git", "commit", "-qm", "large layout")
    root = f.new("probe")
    def check():
        return f.bw("batch", "probe", "--", "test", "-L", "node_modules", ":::", "true")
    check()
    cache = f.store / ".layout-v2"
    # The decoded inventory exceeds the partition threshold. The on-disk
    # frame should save blocks and remain readable on the next invocation.
    original = cache.read_bytes()
    assert original[:4] == bytes.fromhex("28b52ffd") and len(original) < 65536
    stamp = cache.stat().st_ino
    check()
    assert cache.stat().st_ino == stamp
    def zero_frame(size):
        # Single-segment Zstd frame of repeated zero bytes. The valid
        # frame decodes to an invalid inventory checksum at any size.
        frame = bytearray.fromhex("28b52ffda0")
        frame.extend(size.to_bytes(4, "little"))
        while size:
            length = min(size, 131072)
            size -= length
            frame.extend(((length << 3) | 2 | int(size == 0)).to_bytes(3, "little"))
            frame.append(0)
        return frame
    for damaged in [original[:4], original[:-1], original[:12] + b"damaged" + original[19:],
                    zero_frame(512), zero_frame(16777216), zero_frame(16777217)]:
        cache.write_bytes(damaged)
        check()
        assert cache.read_bytes() == original
    # Invalidation must cover all subtrees, including late partitions.
    for i in [0, 18, 34, 63]:
        link = modules / f"pkg{i}/lib/dir19/escape"
        link.symlink_to("../../../../..")
        f.bw("batch", "probe", "--", "touch", "unsafe", ":::", "true", ok=False)
        assert not (root / "unsafe").exists() and not os.path.lexists(root / "node_modules")
        link.unlink()
        check()


def warm_views(f):
    (f.repo / "package-lock.json").write_text("{}")
    (f.repo / "package.json").write_text(json.dumps({"scripts": {"compile": "node compile.js"}}))
    (f.repo / "compile.js").write_text("""
const fs = require('fs')
fs.writeFileSync('observed',process.env.NODE_COMPILE_CACHE || 'none')
fs.mkdirSync('.turbo/cache',{recursive:true})
fs.writeFileSync('.turbo/cache/item','retained')
fs.writeFileSync('artifact',fs.readFileSync('src.js'))
""")
    (f.repo / "src.js").write_text("first")
    f.call("git", "add", ".")
    f.call("git", "commit", "-qm", "custom command")
    a,b = f.new("warm"),f.new("cold")
    def build(name,*opts):
        return f.bw("view",name,*opts,"--","npm","run","compile")
    assert "read-only link" in build("warm","--warm").stderr
    ca,cb = a.parent / ".node-compile", b.parent / ".node-compile"
    assert Path((a / "observed").read_text()) == ca and ca.is_dir()
    (a / "src.js").write_text("edited")
    build("warm","--warm")
    assert (a / "artifact").read_text() == "edited"
    build("cold")
    assert (b / "observed").read_text() == "none" and not cb.exists()
    build("cold","--tree","--warm")
    assert Path((b / "observed").read_text()) == cb and cb.is_dir()
    assert (b / "artifact").read_text() == "first"
    assert ".node-compile" in f.bw("cool","warm").stdout and ca.is_dir()
    assert "Node cache" in f.bw("usage","warm").stdout
    (ca / "escape").symlink_to(b)
    f.bw("cool","warm","--discard-caches",ok=False)
    assert (a / ".turbo/cache/item").exists()
    (ca / "escape").unlink()
    f.bw("cool","warm","--discard-caches")
    assert not ca.exists() and not (a / ".turbo/cache").exists()
    assert cb.is_dir() and (b / ".turbo/cache/item").exists()
    assert (a / "artifact").read_text() == "edited"
    for key in ["NODE_DISABLE_COMPILE_CACHE","NODE_V8_COVERAGE","NODE_COMPILE_CACHE"]:
        f.env[key] = str(f.lab / key)
        build("warm","--warm")
        expected = f.env[key] if key == "NODE_COMPILE_CACHE" else "none"
        assert (a / "observed").read_text() == expected and not ca.exists()
        del f.env[key]
    ca.symlink_to(cb)
    f.bw("view","warm","--warm","--","true",ok=False)
    f.bw("cool","warm","--discard-caches",ok=False)
    assert cb.is_dir()
    ca.unlink()


def flat_build(f):
    from concurrent.futures import ThreadPoolExecutor
    modules = f.repo / "node_modules"
    exe = modules / "dep0/tool"
    exe.write_text("""#!/bin/sh
set -e
if test -L node_modules; then echo link > mode; else echo tree > mode; fi
if echo broken >> node_modules/dep0/index.js; then exit 41; fi
if test -L node_modules && mkdir node_modules/.vite-temp; then exit 42; fi
cat node_modules/dep0/index.js > observed
echo once >> calls
if test -e fail; then exit 17; fi
""")
    exe.chmod(0o755)
    (modules / ".bin").mkdir()
    (modules / ".bin/compile-assets").symlink_to("../dep0/tool")
    (modules / "dep0/.DS_Store").touch()
    (f.repo / "package-lock.json").write_text("{}")
    (f.repo / "package.json").write_text(json.dumps({"scripts": {"build": "compile-assets -c"}}))
    f.call("git", "add", "package.json", "package-lock.json")
    f.call("git", "commit", "-qm", "flat install")
    a, b = f.new("flat"), f.new("other")
    def build(name):
        return f.bw("view", name, "--", "npm", "run", "build")
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(build, ["flat", "other"]))
    assert all("read-only link" in r.stderr for r in results)
    for root in (a,b):
        assert (root / "mode").read_text() == "link\n"
        assert (root / "observed").read_text() == "export default 1"
        assert not os.path.lexists(root / "node_modules")
    assert not (f.store / ".installed").exists()
    cache = f.store / ".layout-v2"
    saved = cache.read_bytes()
    assert saved and "read-only link" in build("other").stderr
    cache.write_bytes(saved[:-10])
    assert "read-only link" in build("other").stderr and cache.read_bytes() == saved
    (modules / "dep0/index.js").write_text("export default 7")
    (a / "fail").touch()
    result = f.bw("view", "flat", "--", "npm", "run", "build", ok=False)
    assert result.returncode == 17 and (a / "calls").read_text() == "once\nonce\n"
    assert (a / "observed").read_text() == "export default 7"
    assert not os.path.lexists(a / "node_modules") and not (modules / ".vite-temp").exists()
    (a / "fail").unlink()
    f.bw("view", "flat", "--tree", "--", "npm", "run", "build")
    assert (a / "mode").read_text() == "tree\n"
    f.bw("view", "flat", "--tree", "--", "npm", "install", ok=False)
    # Invalidate a previously cached layout even when only a deep
    # directory changes. An escape must never reach the child command.
    (modules / "dep0/inner").mkdir()
    assert "read-only link" in build("other").stderr
    before = (b / "calls").read_bytes()
    (modules / "dep0/inner/escape").symlink_to("../../../..")
    f.bw("view", "other", "--", "npm", "run", "build", ok=False)
    assert (b / "calls").read_bytes() == before
    (modules / "dep0/inner/escape").unlink()
    (modules / "workspace").symlink_to("..")
    build("other")
    assert (b / "mode").read_text() == "tree\n"
    (modules / "workspace").unlink()
    (modules / "dep0/escape").symlink_to("../../..")
    f.bw("view", "flat", "--", "npm", "run", "build", ok=False)
    assert not os.path.lexists(a / "node_modules")
    (modules / "dep0/escape").unlink()
    # Stop the foreground process after killing the parent. Refuse to
    # recover any replacement link, even if it has the same target.
    npm = f.lab / "npm"
    npm.write_text("#!/bin/sh\necho $$ > started\nexec sleep 30\n")
    npm.chmod(0o755)
    proc = subprocess.Popen([CLI,"view","flat","--",npm,"run","build"],cwd=f.repo,env=f.env)
    marker = a / "started"
    try:
        deadline = time.monotonic() + 10
        while not marker.exists() or not marker.read_text().strip():
            assert time.monotonic() < deadline and proc.poll() is None
            time.sleep(.01)
        assert (a / "node_modules").is_symlink()
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=5)
        if marker.exists() and marker.read_text().strip():
            try:
                os.kill(int(marker.read_text()), signal.SIGKILL)
            except ProcessLookupError:
                pass
    link = a / "node_modules"
    link.rename(a / "held")
    link.symlink_to(modules)
    f.bw("recover", "flat", "--idle", ok=False)
    assert link.is_symlink()
    link.unlink()
    (a / "held").rename(link)
    f.bw("recover", "flat", "--idle")
    assert not os.path.lexists(link) and not (a.parent / ".borrow").exists()
    assert not list(a.parent.glob(".interrupted-*/project/node_modules"))
    assert (modules / "dep0/index.js").read_text() == "export default 7"


def linked_store(f):
    modules = f.repo / "node_modules"
    (modules / ".store").mkdir()
    (modules / "dep0").rename(modules / ".store/dep0")
    (modules / "dep0").symlink_to(".store/dep0")
    f.bw("view", "linked", "--", "bun", "--no-install", "-e",
         "import v from 'dep0';if(v!==1) throw Error('wrong')")
    assert not (f.store / "linked/project/node_modules").exists()


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions")
    for test in [clean_checkout, checkout_hook, unusual_base, interrupted_load, explicit_lock, lifecycle, linked_store,
                 launches, stacks, drift, recovery, managers, node, npm_install, git_edges, git_only,
                 self_dependency, executable_links, flat_build, warm_views, batches, partitioned_layout]:
        with tempfile.TemporaryDirectory(dir=".") as directory:
            test(Fixture(Path(directory).resolve()))
            print("PASS", test.__name__, flush=True)
