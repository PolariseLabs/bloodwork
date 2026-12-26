"""Copy the version changesets chose into the Blood source and README."""
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def main():
    version = json.loads((ROOT / "package.json").read_text())["version"]
    if not re.fullmatch(r"\d+\.\d+\.\d+(-[a-z]+\.\d+)?", version):
        raise SystemExit(f"Unexpected version {version}")
    package = ROOT / "package.blood"
    old, = re.findall(r'^\s*version: "([^"]+)"$', package.read_text(), re.M)
    # The CLI prints its version in --version and at the top of --help.
    updated = {}
    for name, count in (("package.blood", 1), ("src/main.blood", 2), ("README.md", 1)):
        text = (ROOT / name).read_text()
        if text.count(old) != count:
            raise SystemExit(f"Expected {old} {count} times in {name}")
        updated[name] = text.replace(old, version)
    for name, text in updated.items():
        (ROOT / name).write_text(text)
    print(f"{old} -> {version}")


if __name__ == "__main__":
    main()
