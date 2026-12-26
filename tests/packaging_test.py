"""Exercise the npm preview offline in temporary prefixes and a disposable repo."""
import hashlib
import json
import shlex
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from npm_package import NAME, inspect_tarball
from pressure_test import Fixture
from verify_distribution import check_cli_identity, verify


def check_agents(prefix, env):
    check = TestCase()
    package = prefix / "lib/node_modules" / NAME
    script = package / "agents/setup.mjs"
    home = Path(env["HOME"]) / "Agent's folder"
    home.mkdir()
    profile = dict(env, HOME=str(home))
    codex = home / ".agents/skills/bloodwork/SKILL.md"
    claude = home / ".claude/skills/bloodwork/SKILL.md"
    instructions = home / ".codex/AGENTS.md"
    memory = home / ".claude/CLAUDE.md"
    previous = "Existing preferences\nNo pushes."
    instructions.parent.mkdir()
    instructions.write_text(previous)

    def setup(*args, ok=True):
        result = subprocess.run(["node", script, *args], cwd=home, env=profile, capture_output=True,
                                text=True, timeout=10)
        check.assertEqual(result.returncode, 0 if ok else 1, result.stderr)

    setup("codex")
    check.assertTrue(codex.is_file())
    check.assertFalse(claude.exists())
    check.assertEqual(instructions.read_text(), previous)
    setup("claude")
    check.assertFalse(memory.exists())
    check.assertEqual(codex.read_bytes(), claude.read_bytes())
    assignment, = [line for line in codex.read_text().splitlines() if line.startswith("BW=")]
    check.assertEqual(shlex.split(assignment), ["BW=" + str(package / "bin/bw")])
    for _ in range(2):
        setup("both", "--default")
    for path in [memory, instructions]:
        check.assertEqual(path.read_text().count("<!-- Bloodwork worktree preference -->"), 1)
    check.assertTrue(instructions.read_text().startswith(previous))
    setup("both", "--reset-default")
    check.assertEqual(instructions.read_text(), previous)
    check.assertEqual(memory.read_text(), "")
    override = home / ".codex/AGENTS.override.md"
    override.write_text("Override")
    setup("codex", "--default")
    check.assertTrue(override.read_text().startswith("Override"))
    check.assertIn("bloodwork skill", override.read_text())
    check.assertEqual(instructions.read_text(), previous)
    setup("codex", "--reset-default")
    check.assertEqual(override.read_text(), "Override")
    claude.write_text("User customization")
    setup("both", "--default", ok=False)
    check.assertEqual(override.read_text(), "Override")
    check.assertEqual(claude.read_text(), "User customization")
    custom = home / "elsewhere"
    custom.mkdir()
    profile.update(CLAUDE_CONFIG_DIR=str(custom), CODEX_HOME=str(custom))
    (custom / "CLAUDE.md").symlink_to(instructions)
    setup("both", "--default", ok=False)
    check.assertFalse((custom / "AGENTS.md").exists())
    check.assertFalse((custom / "skills").exists())
    check.assertEqual(instructions.read_text(), previous)
    print("PASS Codex and Claude skill setup, opt-in, repeat, reset, overrides, edits and links")


def check_npm(work, tarball, version, binary):
    check = TestCase()
    data = tarball.read_bytes()
    candidate = binary.read_bytes()
    check.assertEqual(inspect_tarball(data, version), candidate)
    with check.assertRaisesRegex(ValueError, "manifest"):
        inspect_tarball(data, "0.0.0")
    with check.assertRaisesRegex(RuntimeError, "does not match"):
        verify(tarball, "0" * 64, "TESTONLY00")
    # Reject the ad hoc local build before any online ticket lookup.
    with check.assertRaisesRegex(RuntimeError, "Developer ID Application"):
        verify(tarball, hashlib.sha256(data).hexdigest(), "TESTONLY00")
    print("PASS exact CLI bytes, stale manifest, wrong checksum and preview signature refusal")

    env = dict(PATH=os.environ["PATH"], HOME=str(work), npm_config_offline="true",
               npm_config_userconfig=str(work / "user.npmrc"), npm_config_globalconfig=str(work / "global.npmrc"),
               npm_config_update_notifier="false", npm_config_audit="false", npm_config_fund="false")
    prefix = work / "npm prefix"

    def npm(action, package, dest=prefix, success=True):
        return subprocess.run(["npm", action, "-g", "--prefix", dest, "--ignore-scripts", package],
                              cwd=work, env=env, capture_output=True, check=success, timeout=30)

    for name in ("bw", "bloodwork"):
        occupied = work / ("occupied-" + name)
        existing = occupied / "bin" / name
        existing.parent.mkdir(parents=True)
        existing.write_bytes(b"existing tool")
        existing.chmod(0o755)
        result = npm("install", tarball, occupied, success=False)
        check.assertNotEqual(result.returncode, 0)
        check.assertIn(b"EEXIST", result.stderr)
        check.assertEqual(existing.read_bytes(), b"existing tool")
        check.assertEqual(list(existing.parent.iterdir()), [existing])

    npm("install", tarball)
    for name in ("bw", "bloodwork"):
        command = prefix / "bin" / name
        check.assertTrue(command.resolve().is_relative_to(prefix))
        check.assertEqual(command.read_bytes(), candidate)
        result = subprocess.check_output([command, "--version"], cwd=work, timeout=10,
                                         env=dict(PATH="/usr/bin:/bin", HOME=str(work)))
        check.assertEqual(result.strip(), f"bloodwork {version}".encode())
    print("PASS offline npm install, both aliases and command conflicts")

    check_agents(prefix, env)
    fixture = Fixture(work)
    cli = prefix / "bin/bw"
    name = "feature/search"
    for args in [("add",), ("add", name, "--bad", "topic"), ("pulse", "--confirm")]:
        fixture.call(cli, *args, ok=False)
    check.assertEqual(json.loads(fixture.call(cli, "pulse", "--json").stdout), [])
    check.assertFalse(fixture.store.exists())
    root = Path(fixture.call(cli, "add", name).stdout.strip())
    row, = json.loads(fixture.call(cli, "pulse", "--json").stdout)
    check.assertEqual((row["branch"], row["path"], row["packages"]), (name, str(root), "private"))
    check.assertEqual(Path(fixture.call(cli, "path", name).stdout.strip()), root)
    check.assertIn(name, fixture.call(cli, "list").stdout)
    check.assertIn("Would remove", fixture.call(cli, "remove", name, "--discard-packages").stdout)
    check.assertEqual(fixture.call(cli, "pulse", "--json").stdout,
                      fixture.call(cli, "status", "--json").stdout)
    check.assertTrue(root.resolve().is_relative_to(fixture.store))
    dep = Path("node_modules/dep0/index.js")
    (root / dep).write_text("export default 2")
    (root / "build.js").write_text("staged")
    fixture.call("git", "add", "build.js", cwd=root)
    (root / "build.js").write_text("unstaged")
    (root / "note").write_text("untracked")
    original_index = (fixture.repo / ".git/index").read_bytes()

    def preserved():
        check.assertEqual(fixture.call("git", "show", ":build.js", cwd=root).stdout, "staged")
        check.assertEqual((root / "build.js").read_text(), "unstaged")
        check.assertEqual((root / "note").read_text(), "untracked")
        check.assertEqual((root / dep).read_text(), "export default 2")
        check.assertEqual((fixture.repo / dep).read_text(), "export default 1")
        check.assertEqual((fixture.repo / ".git/index").read_bytes(), original_index)

    for action, package in [("install", tarball), ("uninstall", NAME),
                            ("install", tarball), ("uninstall", NAME)]:
        npm(action, package)
        if action == "install":
            check.assertEqual(Path(fixture.call(cli, "ready", name).stdout.strip()), root)
            fixture.call(cli, "remove", name, "--confirm", "--discard-packages", ok=False)
        else:
            for alias in ("bw", "bloodwork"):
                check.assertFalse(os.path.lexists(prefix / "bin" / alias))
        preserved()
    print("PASS worktree, index and private package edits survive reinstall and uninstall")


def check_reports():
    # Synthetic tool output tests only the parser, not Apple's trust decisions.
    team = "TESTONLY00"
    app = ("Identifier=bloodwork\nCodeDirectory v=20500 flags=0x10000(runtime) hashes=1\n"
           "Authority=Developer ID Application: Fixture (TESTONLY00)\nTeamIdentifier=TESTONLY00\nTimestamp=1 Jan")
    check_cli_identity(app, team)
    for altered in [app.replace(team, "OTHER00000"), app.replace("runtime", ""),
                    app.replace("Developer ID", "Other"), app.replace("Timestamp=", "")]:
        with TestCase().assertRaises(RuntimeError):
            check_cli_identity(altered, team)
    print("PASS synthetic Developer ID checks")


if __name__ == "__main__":
    tarball = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(dir=tarball.parent.parent) as directory:
        check_npm(Path(directory), tarball, sys.argv[2], Path(sys.argv[3]))
        check_reports()
