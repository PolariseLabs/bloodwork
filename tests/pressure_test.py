"""Offline, bounded APFS pool experiment. Times exclude compilation and checkout."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

CLI = Path(__file__).resolve().parents[1] / "bloodwork"


class Fixture:
    def __init__(self, lab, packages=1):
        self.lab = lab
        self.repo = lab / "demo ü"
        self.store = lab / ".demo ü.bloodwork"
        self.repo.mkdir()
        self.env = dict(PATH=os.environ["PATH"], HOME=str(lab), GIT_CONFIG_GLOBAL="/dev/null",
                        GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="Test", GIT_COMMITTER_NAME="Test",
                        GIT_AUTHOR_EMAIL="test@example.invalid", GIT_COMMITTER_EMAIL="test@example.invalid",
                        BUN_INSTALL_CACHE_DIR=str(lab / "cache"), npm_config_offline="true")
        self.call("git", "init", "-q", "-b", "main")
        (self.repo / ".gitignore").write_text("node_modules/\n")
        (self.repo / "package.json").write_text(json.dumps({"name":"demo","scripts":{"build":"bun build.js"}}))
        (self.repo / "build.js").write_text("""
import fs from 'node:fs';
import value from 'dep0';
fs.writeFileSync('observed', String(value));
if (fs.existsSync('../wait')) {
  const until = Date.now() + 20000;
  while (!fs.existsSync('../release')) {
    if (Date.now() > until) throw Error('barrier timed out');
    Bun.sleepSync(10);
  }
}
""")
        for i in range(packages):
            pkg = self.repo / f"node_modules/dep{i}"
            pkg.mkdir(parents=True)
            (pkg / "index.js").write_text("export default 1")
            (pkg / "package.json").write_text(json.dumps({"name":f"dep{i}","main":"index.js"}))
        self.call("git", "add", ".")
        self.call("git", "commit", "-qm", "fixture")

    def call(self, *args, cwd=None, ok=True):
        result = subprocess.run(args, cwd=cwd or self.repo, env=self.env, timeout=45,
                                text=True, capture_output=True)
        assert result.returncode >= 0 and (result.returncode == 0) == ok, (args, result)
        return result

    def bw(self, *args, **kwargs):
        return self.call(CLI, *args, **kwargs)

    def new(self, name):
        return Path(self.bw("new", name).stdout.strip())

    def build(self, name):
        return self.bw("view", name, "--", "bun", "run", "build").stderr


def pressure(lab):
    def guard():
        if shutil.disk_usage(lab).free < 2 * 1024**3:
            raise RuntimeError("Need 2 GiB of free space")
    guard()
    fixture = Fixture(lab, 128)
    roots = [fixture.new(f"job{i}") for i in range(4)]
    pool = fixture.store / ".installed"
    report = {}
    for phase, expected in [("first", "creating shared"), ("warm", "reused installed")]:
        guard()
        start = time.monotonic()
        log = fixture.build("job0")
        report[phase + "_ms"] = round(1000 * (time.monotonic() - start), 2)
        assert expected in log and (roots[0] / "observed").read_text() == "1"
    (roots[0] / "observed").unlink()
    for root in roots:
        (root.parent / "wait").touch()
    guard()
    with ThreadPoolExecutor(4) as executor:
        start = time.monotonic()
        jobs = [executor.submit(fixture.build, f"job{i}") for i in range(4)]
        try:
            while not all((root / "observed").exists() for root in roots):
                for job in jobs:
                    if job.done():
                        raise AssertionError(job.result())
                assert time.monotonic() - start < 15
                time.sleep(.01)
            report["all_four_ready_ms"] = round(1000 * (time.monotonic() - start), 2)
            assert not pool.exists()
            assert len({(r / "node_modules").stat().st_ino for r in roots}) == 4
            fixture.bw("ready", "job0", ok=False)
            fixture.bw("stack", "job0", "busychild", ok=False)
            guard()
        finally:
            for root in roots:
                (root.parent / "release").touch()
        logs = [job.result() for job in jobs]
    report["created"] = sum("creating shared" in log for log in logs)
    report["reused"] = sum("reused installed" in log for log in logs)
    assert (report["created"], report["reused"]) == (3, 1)
    assert pool.is_dir() and not list(fixture.store.glob("*/.borrow"))
    for root in roots:
        assert not (root / "node_modules").exists() and (root / "observed").read_text() == "1"
    print(json.dumps(report))


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable assertions")
    with tempfile.TemporaryDirectory(dir=".") as directory:
        pressure(Path(directory).resolve())
