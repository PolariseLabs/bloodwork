"""Read-only command views and pool lifecycle in a temporary Git checkout."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import tempfile

cli = Path(__file__).resolve().parents[1] / "bloodwork"

def exercise(lab):
    source = lab / "repo with spaces"
    source.mkdir()
    env = dict(HOME=str(lab), PATH=os.environ["PATH"], GIT_CONFIG_GLOBAL="/dev/null",
               GIT_CONFIG_NOSYSTEM="1", BUN_INSTALL_CACHE_DIR=str(lab / "cache"))
    def call(*args, cwd=source, ok=True):
        p = subprocess.run(args, env=env, cwd=cwd, timeout=100, text=True, capture_output=True)
        assert (p.returncode == 0) == ok, (args, p.stdout[-200:], p.stderr[-400:])
        return p
    call("git", "init", "-b", "main")
    (source / ".gitignore").write_text("node_modules/\n")
    (source / "p").mkdir()
    (source / "p/index.js").write_text("export default 2")
    (source / "p/package.json").write_text('{"name":"p","main":"index.js"}')
    (source / "package.json").write_text(json.dumps({"name":"project","scripts":{"build":"bun make.js"}}))
    (source / "make.js").write_text('''import fs from "node:fs"
import value from "pkg"
import local from "p"
import nested from "./p/node_modules/pkg/index.js"
if (value !== 7 || local !== 9 || nested !== 3) throw Error("wrong package")
let blocked = false
try { fs.appendFileSync("node_modules/pkg/index.js", "bad") } catch { blocked = true }
if (!blocked) throw Error("writable base")
fs.mkdirSync("node_modules/.vite-temp",{recursive:true})
fs.writeFileSync("node_modules/.vite-temp/file","test")
fs.unlinkSync("node_modules/.vite-temp/file")
fs.mkdirSync(".turbo/cache",{recursive:true})
fs.writeFileSync(".turbo/cache/test","disposable")
fs.writeFileSync("result","ok")
''')
    for loc,n in [(source,7),(source/"p",3)]:
        pkg = loc/"node_modules/pkg"
        pkg.mkdir(parents=True)
        (pkg/"index.js").write_text(f"export default {n}")
        (pkg/"package.json").write_text('{"name":"pkg","main":"index.js"}')
    (source/"node_modules/p").symlink_to("../p")
    call("git","add",".")
    call("git","-c","user.name=Test","-c","user.email=t@example.invalid","commit","-qm","test")
    def agent(n):
        root=Path(call(cli,"new",n).stdout.strip())
        (root/"p/index.js").write_text("export default 9")
        return root
    first,second = [agent(n) for n in ["red","blue"]]
    def view(n,*cmd,ok=True):
        return call(cli,"view",n,"--",*cmd,ok=ok)
    view("red","sh","-c","echo bad >>node_modules/pkg/index.js",ok=False)
    assert not (first/"node_modules").exists()
    view("red","bun","add","fake-package",ok=False)
    assert view("red","sh","-c","exit 17",ok=False).returncode==17
    print("PASS write blocked, exit propagation, cleanup")
    def build(n):return view(n,"bun","run","build")
    assert "creating shared" in build("red").stderr
    pool = lab/".repo with spaces.bloodwork/.installed/project/node_modules/pkg"
    remembered=pool.stat().st_ino
    assert "reused installed" in build("blue").stderr and pool.stat().st_ino==remembered
    for root in [first,second]:
        assert (root/"result").read_text()=="ok"
        assert not (root/".turbo/cache").exists() and not (root/"node_modules").exists()
    print("PASS first build, second build reused the same folder, private source, no leaked packages")
    with ThreadPoolExecutor(2) as jobs:list(jobs.map(build,["red","blue"]))
    assert pool.is_dir() and (source/"node_modules/pkg/index.js").read_text()=="export default 7"
    (first/"bun.lock").write_text("different")
    view("red","true",ok=False)
    (second/"node_modules").mkdir()
    (second/"node_modules/owned").write_text("keep")
    view("blue","true",ok=False)
    assert (second/"node_modules/owned").read_text()=="keep"
    print("PASS concurrent builds, original unchanged, lock and private install protected")
if __name__=="__main__":
    with tempfile.TemporaryDirectory(dir=".") as temp:exercise(Path(temp).resolve())
