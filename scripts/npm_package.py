"""Assemble a dependency-free npm tarball from the tested Mac binary."""
import gzip
from io import BytesIO
import json
from pathlib import Path
import tarfile

NAME = "@polarise/bloodwork"
AGENT_FILES = ("agents/setup.mjs", "agents/INSTALL.md", "agents/bloodwork/SKILL.md")
REPO_FILES = ("LICENSE", "README.md", *AGENT_FILES)


def metadata(version):
    return {
        "name": NAME,
        "version": version,
        "description": "Git worktrees with private APFS copies of installed packages",
        "keywords": ["git-worktree", "git-worktrees", "worktree", "git", "cli", "macos", "apple-silicon",
                     "apfs", "copy-on-write", "node_modules", "monorepo", "ai-agents", "coding-agents",
                     "claude-code", "codex", "developer-tools"],
        "license": "MIT",
        "repository": {"type": "git", "url": "git+https://github.com/PolariseLabs/bloodwork.git"},
        "publishConfig": {"access": "public"},
        "os": ["darwin"],
        "cpu": ["arm64"],
        "bin": {"bw": "bin/bw", "bloodwork": "bin/bw"},
    }


def npm_package(out, version, candidate, help_text, notices):
    files = {"package.json": (json.dumps(metadata(version), indent=2) + "\n").encode(),
             "bin/bw": candidate, "USAGE.txt": help_text, **notices}
    for name in REPO_FILES:
        files[name] = (Path(__file__).resolve().parents[1] / name).read_bytes()
    path = out / f"bloodwork-{version}-macos-arm64.tgz"
    with path.open("xb") as target, gzip.GzipFile(filename="", fileobj=target, mode="wb", mtime=0) as stream:
        with tarfile.open(fileobj=stream, mode="w", format=tarfile.USTAR_FORMAT) as archive:
            for name, data in sorted(files.items()):
                if any(prefix in data for prefix in (b"/" + b"Users/", b"/private/" + b"var/folders/")):
                    raise RuntimeError(f"Local path in {name}")
                entry = tarfile.TarInfo("package/" + name)
                entry.size = len(data)
                entry.mode = 0o755 if name == "bin/bw" else 0o644
                archive.addfile(entry, BytesIO(data))
    return path


def inspect_tarball(data, version):
    """Read only the known files. Never extract to disk or run an install hook."""
    names = {"bin/bw", "USAGE.txt", "package.json", *REPO_FILES, "Blood-runtime/LICENSE",
             "Blood-runtime/THIRD-PARTY-NOTICES.md", "Blood-runtime/UNICODE-LICENSE.txt"}
    with tarfile.open(fileobj=BytesIO(data), mode="r:gz") as archive:
        files = {}
        for entry in archive:
            key = entry.name.removeprefix("package/")
            if (entry.name != "package/" + key or key not in names or key in files or
                    not entry.isfile() or entry.mode != (0o755 if key == "bin/bw" else 0o644)):
                raise ValueError(f"Unexpected npm entry or permissions: {entry.name}")
            files[key] = archive.extractfile(entry).read()
    if set(files) != names or not all(files.values()):
        raise ValueError("Incomplete npm tarball")
    if files["package.json"] != (json.dumps(metadata(version), indent=2) + "\n").encode():
        raise ValueError("Unexpected npm manifest")
    if not files["USAGE.txt"].startswith(f"Bloodwork {version} |".encode()):
        raise ValueError("Unexpected CLI version in usage text")
    for name in REPO_FILES:
        if files[name] != (Path(__file__).resolve().parents[1] / name).read_bytes():
            raise ValueError(f"Unexpected repository file: {name}")
    return files["bin/bw"]
