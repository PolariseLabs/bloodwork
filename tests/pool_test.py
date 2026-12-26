"""Exercise parallel native directory handoff on an APFS volume."""

import os
import subprocess
import tempfile
from pathlib import Path

CLI = Path(__file__).resolve().parents[1] / "bloodwork"


def run(*args, code=0):
    result = subprocess.run([CLI, *args], capture_output=True, text=True, timeout=60)
    assert result.returncode == code, (args, result.stderr)
    return result.stdout.strip()


def main():
    if not __debug__:
        raise SystemExit("Enable assertions")
    with tempfile.TemporaryDirectory(dir=".") as tmp:
        lab = Path(tmp).resolve()
        source = lab / "developer"
        pool = lab / "ordinary folders"
        (source / "node_modules").mkdir(parents=True)
        (source / ".env").write_text("omitted")
        (source / "module").write_text("before")
        (source / "node_modules/dep").write_text("original")
        (source / "node_modules/current").symlink_to("../module")
        run("reserve", source, pool, "0", code=1)
        run("reserve", source, pool, "7")
        assert "7 available" in run("list", pool)
        # Model a producer interrupted after claiming its seed.
        next(pool.glob(".ready-*")).rename(pool / ".seed")
        run("refill", pool, "3")
        assert "10 available" in run("list", pool)
        (source / "module").write_text("human edit")
        jobs = [subprocess.Popen([CLI, "start", pool, f"task-{i}"], stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True) for i in range(10)]
        paths = []
        for i, job in enumerate(jobs):
            stdout, stderr = job.communicate(timeout=30)
            assert job.returncode == 0, stderr
            root = Path(stdout.strip())
            paths.append(root)
            assert root == pool / f"task-{i}/project"
            assert not os.path.ismount(root) and not (root / ".git").exists()
            assert not (root / ".env").exists()
            assert (root / "module").read_text() == "before"
            (root / "module").write_text(f"task {i}")
            (root / "node_modules/dep").write_text(f"dep {i}")
        run("start", pool, "overflow", code=1)
        assert "0 available" in run("list", pool)
        run("refill", pool, "1", code=1)
        for i, root in enumerate(paths):
            assert (root / "node_modules/current").read_text() == f"task {i}"
            assert (root / "node_modules/dep").read_text() == f"dep {i}"
        assert (source / "node_modules/dep").read_text() == "original"
        assert (source / "module").read_text() == "human edit"
        child = Path(run("stack", pool, "task-1", "followup"))
        (child / "module").write_text("add-on")
        bundle = lab / "changes"
        run("export", pool, "task-1", bundle)
        assert (bundle / "before/module").read_text() == "before"
        assert (bundle / "after/module").read_text() == "task 1"
        assert not (bundle / "after/node_modules").exists()
        run("apply", bundle, source, code=1)
        assert (source / "module").read_text() == "human edit"
        (paths[1] / "module").write_text("later")
        followup = lab / "child"
        run("export", pool, "followup", followup, "module")
        assert (followup / "before/module").read_text() == "task 1"
        assert (followup / "after/module").read_text() == "add-on"
        print("PASS: ten simultaneous claims, isolated writes, stable base, parent drift and stacked handoffs")


if __name__ == "__main__":
    main()
