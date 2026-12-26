"""Verify a native npm package against the trusted release build checksum.

The checksum must come from the verified build. For Developer ID signed builds
codesign checks for a notarization ticket online. No code from the package runs.
"""
import argparse
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile
import tarfile

from npm_package import inspect_tarball

ROOT = Path(__file__).resolve().parents[1]


def report(*args):
    result = subprocess.run(args, timeout=120, capture_output=True, text=True,
                            env=dict(os.environ, LC_ALL="C", LANG="C"))
    output = (result.stdout + "\n" + result.stderr).strip()
    if result.returncode:
        raise RuntimeError(f"{Path(args[0]).name} rejected the download\n{output}")
    return output


def check_cli_identity(output, team):
    lines = output.splitlines()
    leaf = next((line for line in lines if line.startswith("Authority=")), "")
    if (not leaf.startswith("Authority=Developer ID Application: ") or
            not leaf.endswith(f" ({team})") or f"TeamIdentifier={team}" not in lines or
            "Identifier=bloodwork" not in lines):
        raise RuntimeError("Expected a Developer ID Application signature from the release team")
    if not any(re.fullmatch(r"Timestamp=.+", line) for line in lines):
        raise RuntimeError("Missing secure CLI timestamp")
    if not any(re.match(r"CodeDirectory .*flags=0x[\da-fA-F]+\([^)]*\bruntime\b", line)
               for line in lines):
        raise RuntimeError("Expected hardened runtime")


def verify(package, digest, team):
    if not re.fullmatch(r"[A-Z0-9]{10}", team):
        raise ValueError("Expected a 10-character Apple team ID")
    data = package.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise RuntimeError("npm tarball does not match the verified build")
    version, = re.findall(r'^\s*version: "([^"]+)"$', (ROOT / "package.blood").read_text(), re.M)
    with tempfile.TemporaryDirectory(prefix="bw-distribution-") as work:
        binary = Path(work) / "bw"
        binary.write_bytes(inspect_tarball(data, version))
        binary.chmod(0o755)
        if report("/usr/bin/lipo", "-archs", binary) != "arm64":
            raise RuntimeError("Expected an Apple silicon CLI")
        report("/usr/bin/codesign", "--verify", "--strict", binary)
        check_cli_identity(report("/usr/bin/codesign", "--display", "--verbose=4", binary), team)
        report("/usr/bin/codesign", "--verify", "--strict", "--check-notarization",
               "-R=notarized", binary)
    if package.read_bytes() != data:
        raise RuntimeError("npm package changed during verification")
    return digest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("--sha256", required=True, help="tarball hash from verified SHA256SUMS")
    parser.add_argument("--team-id", required=True, help="expected Apple developer team ID")
    args = parser.parse_args()
    try:
        digest = verify(args.package, args.sha256, args.team_id)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, tarfile.TarError) as error:
        raise SystemExit(f"Distribution check failed: {error}")
    print(f"Verified npm package SHA256 {digest}  {args.package.name}")
