"""Run the integration matrix against a built CLI, using only disposable inputs."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"
SUITES = ("daily", "view", "regression", "pressure", "linked", "demand", "pool", "integration", "open")


def verify(binary):
    if not __debug__ or sys.platform != "darwin" or os.uname().machine != "arm64":
        raise SystemExit("Run natively on Apple silicon with APFS and Python assertions enabled")
    archs = subprocess.check_output(["lipo", "-archs", binary], text=True, timeout=15).split()
    if archs != ["arm64"]:
        raise SystemExit("Expected only an arm64 executable")
    for tool in ("bun", "node", "npm", "git", "but"):
        if not shutil.which(tool):
            raise SystemExit(f"Full integration suite requires {tool} on PATH")
    if shutil.disk_usage(ROOT).free < 4 * 1024**3:
        raise SystemExit("Need 4 GiB free for integration tests")
    # Keep the suite outside the caller's checkout and isolate user config.
    lab = Path(tempfile.mkdtemp(prefix="bw-suite-", dir=ROOT.parent)).resolve()
    try:
        shutil.copy2(binary, lab / "bloodwork")
        cases = lab / "tests"
        cases.mkdir()
        for suite in SUITES:
            shutil.copyfile(TESTS / f"{suite}_test.py", cases / f"{suite}_test.py")
        home = lab / "home"
        home.mkdir()
        env = dict(HOME=str(home), PATH=os.environ["PATH"], BUN_INSTALL_CACHE_DIR=str(home / "cache"),
                   GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null", npm_config_offline="true")
        for suite in SUITES:
            print(f"Running {suite}", flush=True)
            args = [sys.executable, "-B", cases / f"{suite}_test.py"]
            if suite == "open":
                sys.path.insert(0, str(TESTS))
                try:
                    from pressure_test import Fixture
                finally:
                    sys.path.pop(0)
                fixture = lab / "fixture"
                fixture.mkdir()
                args.append(Fixture(fixture).repo)
            subprocess.run(args, cwd=lab, env=env, check=True, timeout=420)
    finally:
        if str(lab) in subprocess.check_output(["/sbin/mount"], text=True, timeout=15):
            raise RuntimeError(f"Mount remains, preserving {lab}")
        shutil.rmtree(lab)


if __name__ == "__main__":
    verify(Path(sys.argv[1]).resolve() if len(sys.argv) == 2 else ROOT / "bloodwork")
