# Contributing

## Build

You need an Apple silicon Mac, [Blood](https://github.com/anomalyco/blood) 0.0.22 and the Xcode command line tools.

```sh
blood build
./bloodwork --version
```

| Directory | Contents |
| --- | --- |
| [src](src/) | The CLI, starting at [main.blood](src/main.blood) |
| [tests](tests/) | Blood tests and Python integration tests |
| [agents](agents/) | Setup steps and skill for Claude Code and Codex |
| [scripts](scripts/) | Test runner, packaging and README generator |
| [website](website/) | The homepage |

## Test

Run `blood test` while you work. Before opening a pull request, run everything:

```sh
blood test
blood check
blood lint
blood build
python3 -B scripts/readme.py --check
python3 -B scripts/verify.py
```

The integration tests need Python 3.9 or later, Git, Bun, Node, npm, GitButler's `but` and 4 GiB of free space. They only touch temporary repositories.

`README.md` is generated. Edit [scripts/readme.py](scripts/readme.py), then run `python3 -B scripts/readme.py`. It also copies the agent files to the website.

## Release

1. Run `npx changeset` with any change users will notice, and commit the file it writes.
2. On `main`, the release workflow gathers those files into a "Version Bloodwork" pull request.
3. Merging that pull request builds and tests the CLI on a Mac, then adds it to GitHub Releases. The same file goes to npm if the repository variable `NPM_PUBLISH` is `true`.

To build the package yourself, run `python3 -B scripts/release_macos.py releases`. Builds have an ad hoc signature and aren't notarized.
