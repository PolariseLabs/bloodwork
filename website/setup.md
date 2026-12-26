# Set up Bloodwork for a coding agent

These steps are for an agent whose user asked it to install Bloodwork. Run each command separately and stop if one fails.

## 1. Check the Mac

Bloodwork needs an Apple silicon Mac, macOS 15 or later, an APFS disk, Git, Node and npm.

```sh
uname -sm
sw_vers -productVersion
git --version && npm --version
```

The first command should print `Darwin arm64`. If anything is missing, tell the user and stop.

## 2. Install the CLI

```sh
npm install -g --ignore-scripts @polarise/bloodwork@alpha
"$(npm prefix -g)/bin/bloodwork" --version
```

The version should start with `bloodwork`. Never use `sudo` or `--force`, and never install a package with a different name.

If npm reports that `bw` or `bloodwork` already exists, or that it can't write to the global folder, use a separate one instead:

```sh
npm install -g --ignore-scripts --prefix "$HOME/.bloodwork-cli" @polarise/bloodwork@alpha
"$HOME/.bloodwork-cli/bin/bloodwork" --version
```

## 3. Install the skill

Set up only the client you are running in: `claude` for Claude Code or `codex` for Codex. Use `both` only if the user asked for both.

```sh
node "$(npm root -g)/@polarise/bloodwork/agents/setup.mjs" claude
```

If you used the separate folder, run this instead:

```sh
node "$HOME/.bloodwork-cli/lib/node_modules/@polarise/bloodwork/agents/setup.mjs" claude
```

The command prints the skill's path. It keeps any existing or edited skill and stops instead of replacing it. Read the installed skill.

## 4. Tell the user

- Give the CLI version and the skill's path.
- Say that a new session loads the skill, as `/bloodwork` in Claude Code or `$bloodwork` in Codex.
- Offer to make Bloodwork the default for new worktrees. Without it, the user may need to ask for Bloodwork by name. Only if the user agrees, run the same setup command with `--default` at the end. `--reset-default` undoes it.

Do not create a worktree, change a project or edit a shell profile during setup.
