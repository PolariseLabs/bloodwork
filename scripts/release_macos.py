"""Build and test Apple silicon macOS candidates. Never uploads, signs with credentials or publishes."""
from pathlib import Path
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from verify import ROOT, SUITES, verify
from readme import render
from npm_package import REPO_FILES, npm_package

SOURCES = ("cache", "changes", "demand", "folders", "frozen", "gitcore", "index",
           "instant", "lifecycle", "main", "project", "view")


def run(*args, cwd=ROOT, **options):
    return subprocess.run(args, cwd=cwd, check=True, timeout=300, **options)


def pack(path, files):
    with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(files.items()):
            if any(prefix in data for prefix in (b"/" + b"Users/", b"/private/" + b"var/folders/")):
                raise RuntimeError(f"Local path in {name}")
            info = zipfile.ZipInfo(name)
            info.external_attr = (0o100755 if name == "bw" else 0o100644) << 16
            archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(path) as archive:
        assert archive.testzip() is None and set(archive.namelist()) == set(files)


def main(out):
    if not __debug__ or sys.platform != "darwin" or os.uname().machine != "arm64":
        raise SystemExit("Requires native Python on Apple silicon, macOS, assertions, Blood 0.0.22 and Xcode tools")
    if out.exists():
        raise SystemExit("Choose a new output directory")
    blood = Path(shutil.which("blood") or "blood").resolve()
    toolchain = blood.parent
    if not run(blood, "--version", capture_output=True).stdout.startswith(b"blood 0.0.22 "):
        raise SystemExit("Expected Blood 0.0.22")
    sources = [f"src/{name}.blood" for name in SOURCES]
    sources += [f"tests/{name}_test.py" for name in SUITES]
    sources += ["package.blood", "tests/main_tests.blood", ".gitignore", *REPO_FILES,
                "CHANGELOG.md", "CONTRIBUTING.md",
                "scripts/verify.py", "scripts/release_macos.py", "scripts/readme.py",
                "scripts/npm_package.py", "scripts/version.py",
                "scripts/verify_distribution.py", "tests/packaging_test.py"]
    snapshot = {name: (ROOT / name).read_bytes() for name in sources}
    for step in ("test", "check", "lint", "build"):
        run(blood, step)
    run(sys.executable, "-B", "tests/view_test.py")
    with tempfile.TemporaryDirectory(prefix="bw-release-", dir=out.parent) as temporary:
        lab = Path(temporary)
        binary = lab / "bw"
        run(blood, "build", "--release", "--lto", "full", "-o", binary,
            env=dict(os.environ, BLOOD_CPU="generic"))
        run("codesign", "--force", "--sign", "-", "--timestamp=none", "--options", "runtime",
            "--identifier", "bloodwork", binary)
        run("codesign", "--verify", "--strict", binary)
        candidate = binary.read_bytes()
        print("Testing arm64", flush=True)
        verify(binary)
        if binary.read_bytes() != candidate:
            raise RuntimeError("Executable changed during verification")
        version = run(binary, "--version", capture_output=True, text=True).stdout.split()[1]
        if f'version: "{version}"' not in (ROOT / "package.blood").read_text():
            raise RuntimeError("Version mismatch")
        help_text = run(binary, "--help", capture_output=True).stdout
        if snapshot["README.md"] != render(help_text.decode()).encode():
            raise RuntimeError("Run python3 -B scripts/readme.py")
        target = lab / "result"
        target.mkdir()
        if any((ROOT / name).read_bytes() != data for name, data in snapshot.items()):
            raise RuntimeError("Source changed during testing. Rebuild from a stable directory.")
        pack(target / f"bloodwork-{version}-source.zip",
             snapshot)
        notices = {f"Blood-runtime/{name}": (toolchain / name).read_bytes()
                   for name in ("LICENSE", "THIRD-PARTY-NOTICES.md", "UNICODE-LICENSE.txt")}
        tarball = npm_package(target, version, candidate, help_text, notices)
        digest = hashlib.sha256(tarball.read_bytes()).hexdigest()
        run(sys.executable, "-B", "tests/packaging_test.py", tarball, version, binary)
        if hashlib.sha256(tarball.read_bytes()).hexdigest() != digest or binary.read_bytes() != candidate:
            raise RuntimeError("CLI or npm package changed during testing")
        sums = "".join(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n"
                       for path in sorted(target.iterdir()) if path.suffix in (".zip", ".tgz"))
        (target / "SHA256SUMS").write_text(sums)
        target.rename(out)
        print(sums, flush=True)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python3 -B release_macos.py NEW_OUTPUT_DIRECTORY")
    main(Path(sys.argv[1]).resolve())
