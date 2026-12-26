"""Run on macOS beside bloodwork with Bun on PATH. Only modifies a temp fixture."""

import json
import os
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "bloodwork"


def exercise(base):
    repo, store = base / "input", base / "store"
    repo.mkdir()
    (repo / ".env").write_text("private")
    (repo / "bun.lock").write_text("initial")
    (repo / "package.json").write_text('{"name":"app"}')
    (repo / "lib").mkdir()
    (repo / "lib/.env.local").write_text("private")
    module = repo / "node_modules"
    for package in ("math-a", "math-b", "other"):
        d = module / package
        d.mkdir(parents=True)
        (d / "package.json").write_text(json.dumps({"name": package, "main": "index.js"}))
        (d / "index.js").write_text('export default 21')
    (module / "math-a/index.js").write_text('import b from "math-b";export default 2*b')
    (module / "math-b/.env").write_text("private")
    (module / "link").symlink_to("../lib")
    (repo / "lib/count.test.ts").write_text(
        'import {expect,test} from "bun:test";import a from "math-a";test("count",()=>expect(a).toBe(42))'
    )

    def invoke(command, name, *args, code=0):
        p = subprocess.run([CLI, command, repo, store, name, *args], capture_output=True,
                           text=True, cwd=base, timeout=60)
        assert p.returncode == code, (p.returncode, p.stderr[-600:])
        return p.stdout.strip()

    def open_task(index):
        path = Path(invoke("open", f"task-{index}"))
        assert not (path / "lib/.env.local").exists() and not (path / ".env").exists()
        assert not (path / "node_modules").exists()
        return path

    with ThreadPoolExecutor(10) as executor:
        tasks = list(executor.map(open_task, range(10)))
    assert len(set(tasks)) == 10

    for i in (0, 1):
        invoke("run", f"task-{i}", "--", "bun", "test", "./lib/count.test.ts")
        deps = tasks[i] / "node_modules"
        assert (deps / "math-b/index.js").is_file()
        assert not (deps / "math-b/.env").exists()
        assert (deps / "link").resolve() == tasks[i] / "lib"
        assert not (deps / "other").exists()
    override = tasks[0] / "node_modules/math-b/index.js"
    def package_bytes(name):
        report = subprocess.check_output([CLI, "usage", store, name], text=True, timeout=30)
        line = report.splitlines()[1].split("\t")
        assert line[0] == "node_modules" and int(line[1]) > 0 and int(line[2]) > 0
        return int(line[3])

    assert package_bytes("task-0") == package_bytes("task-1") == 0
    override.write_text("export default 99")
    assert package_bytes("task-0") > 0
    assert package_bytes("task-1") == 0
    assert (module / "math-b/index.js").read_text() == "export default 21"
    assert (tasks[1] / "node_modules/math-b/index.js").read_text() == "export default 21"
    # Prove both resolutions still work after an in-place change in a package.
    (tasks[0] / "lib/changed.test.ts").write_text(
        'import {expect,test} from "bun:test";import a from "math-a";test("count",()=>expect(a).toBe(198))'
    )
    with ThreadPoolExecutor(2) as executor:
        changed = executor.submit(invoke, "run", "task-0", "--", "bun", "test", "./lib/changed.test.ts")
        original = executor.submit(invoke, "run", "task-1", "--", "bun", "test", "./lib/count.test.ts")
        changed.result()
        original.result()
    assert not (tasks[0] / "node_modules/other").exists()
    assert not (tasks[1] / "node_modules/other").exists()
    child = Path(subprocess.check_output([CLI, "stack", store, "task-0", "child"],
                                         text=True, timeout=30).strip())
    assert Path(invoke("ready", "child")) == child
    assert (child / "node_modules/other/index.js").exists()
    assert (child / "node_modules/math-b/index.js").read_text() == "export default 99"
    assert Path(invoke("ready", "task-0")) == tasks[0]
    assert override.read_text() == "export default 99"
    assert (tasks[0] / "node_modules/other/index.js").is_file()
    assert invoke("run", "task-0", "--", "bun", "-e",
                  'import math from "math-a";console.log(math)') == "198"
    (tasks[2] / "node_modules").symlink_to(module)
    invoke("ready", "task-2", code=1)
    (tasks[3] / "bun.lock").write_text("changed")
    invoke("ready", "task-3", code=1)
    (tasks[3] / "bun.lock").unlink()
    invoke("run", "task-3", "--", "bun", "install", "--offline")
    invoke("ready", "task-3")
    assert not (tasks[3] / "node_modules/other").exists()
    assert (repo / "bun.lock").read_text() == "initial"
    (module / "bad-link").symlink_to(base)
    invoke("ready", "task-4", code=1)
    assert not (tasks[4] / "node_modules").exists()
    (module / "bad-link").unlink()
    # A first command can request the entire root install without a test first.
    whole = Path(invoke("ready", "task-5"))
    assert (whole / "node_modules/other/index.js").read_text() == "export default 21"
    assert not (whole / "node_modules/math-b/.env").exists()
    (whole / "node_modules/other/index.js").unlink()
    invoke("ready", "task-5")
    assert not (whole / "node_modules/other/index.js").exists()
    assert (module / "other/index.js").is_file()
    existing = tasks[0] / "lib/.turbo/cache"
    existing.mkdir(parents=True)
    (existing / "important").write_text("keep")
    config = {"scripts": {"build": "mkdir -p .next/cache/turbopack .turbo/cache; "
               "echo c > .next/cache/turbopack/store; echo x > .turbo/cache/key; "
               "echo app > .next/BUILD_ID"}}
    (tasks[0] / "package.json").write_text(json.dumps(config))
    invoke("run", "task-0", "--", "bun", "run", "build")
    assert (existing / "important").read_text() == "keep"
    assert not (tasks[0] / ".turbo/cache").exists()
    assert not (tasks[0] / ".next/cache/turbopack").exists()
    assert (tasks[0] / ".next/BUILD_ID").read_text().strip() == "app"
    invoke("run", "task-0", "--", "/bin/sh", "-c", "exit 7", code=7)
    print("PASS concurrent cold open, selective imports, private edits, APFS usage, stack, lock drift, cache lifecycle")



def independent_install(base):
    source, store = base / "source", base / "agents"
    env = {"PATH": os.environ["PATH"], "HOME": str(base), "BUN_INSTALL_CACHE_DIR": str(base / "cache")}

    def run(*args, cwd=base):
        return subprocess.check_output(args, cwd=cwd, env=env, text=True, timeout=60).strip()

    def select(folder, version):
        config = {"name": "app", "dependencies": {"widget": f"file:./v{version}"}}
        (folder / "package.json").write_text(json.dumps(config))

    # Local packages make a real version change possible entirely offline.
    for version in (1, 2):
        folder = source / f"v{version}"
        folder.mkdir(parents=True)
        config = {"name": "widget", "version": f"{version}.0.0", "main": "index.js"}
        (folder / "package.json").write_text(json.dumps(config))
        (folder / "index.js").write_text(f"export default {version}")

    select(source, 1)
    run("bun", "install", "--offline", cwd=source)
    original = (source / "bun.lock").read_bytes()
    first = Path(run(CLI, "ready", source, store, "first"))
    second = Path(run(CLI, "ready", source, store, "second"))
    select(first, 2)
    run(CLI, "run", source, store, "first", "--", "bun", "install", "--offline")
    assert (first / "bun.lock").read_bytes() != original
    assert (source / "bun.lock").read_bytes() == (second / "bun.lock").read_bytes() == original
    script = 'import v from "widget";console.log(v)'
    assert [run("bun", "--no-install", "-e", script, cwd=p) for p in (first, second, source)] == ["2", "1", "1"]
    print("PASS private offline upgrade and independent dependency versions")


if __name__ == "__main__":
    if not shutil.which("bun") or not __debug__:
        raise SystemExit("Requires Bun and enabled assertions.")
    with tempfile.TemporaryDirectory(dir=".") as tmp:
        exercise(Path(tmp).resolve())
        independent_install(Path(tmp).resolve())
