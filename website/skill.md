---
name: bloodwork
description: Create, resume, inspect or retire Bloodwork Git worktrees on Apple silicon Macs. Use for requested worktrees, isolated branches for parallel agents, private installed packages or Bloodwork recovery. Ordinary edits in the current checkout do not need a new worktree.
---

# Bloodwork

Use the user's chosen branch, revision and worktree when given. If a host already provided an isolated checkout, stay there unless another worktree is needed. Follow the project's Git policy. A worktree request does not authorize commits, pushes, merges, dependency upgrades or deletion.

## Start in the original checkout

Use this executable for every command below. Repeat the assignment in fresh shells. Verify the version begins with `bloodwork` so a different `bw` command never receives project arguments.

```sh
BW=bloodwork
"$BW" --version
"$BW" pulse --json
"$BW" list
```

- Use a trusted Git checkout on APFS. Keep its package installation stable during setup. Each worktree gets its own files and index. Git hooks, configuration and refs are shared. This provides no sandbox.
- Read the JSON fields `name`, `branch`, `path`, `state` and `packages`. The separate `list` command includes unmanaged Git worktrees too. Never commandeer someone else's branch. If resuming the same task, confirm the branch and inspect local edits before continuing. If unrelated, choose a new unique name.
- Assign one directory per writer. Pick a short ASCII branch name such as `fix/search-timeout`. Never share a mutable checkout across agents. New worktrees start from commits, so uncommitted source edits and local secrets stay behind. If the task needs those edits, resolve that before branching.

## Open and verify

For a new task, use `--create-only` from the original checkout even if the name looked free. Replace the example name with the selected one. Check every exit status. On failure, stop before editing.

```sh
name=fix/search-timeout
work=$("$BW" add "$name" --create-only) &&
  test -n "$work" && test -d "$work" &&
  git -C "$work" status --short --branch
```

If the name is busy or taken, never retry without `--create-only`. For a name you chose, select another unused name. For an explicit user branch, inspect the collision and ask before changing branches. The flag protects creation only. It does not lock the directory after the command exits.

To resume an assigned task, use `"$BW" path "$name"` after confirming the existing worktree belongs to that task. Check that the reported branch matches the intended branch and the path matches the managed row. Use the returned absolute directory as the working directory of every subsequent command, edit and agent handoff. A shell's `cd` may not persist. Do not fall back to editing the original directory.

- To start from a specific commit append `--from REV`. To use a free existing local branch append `--branch BRANCH` and verify that branch instead.
- `add` makes private writable copies of available installed packages. For source only, use `new "$name" --create-only` and later `add "$name"` in your own worktree to load packages. Use normal project commands inside the worktree. Skip reinstalls when dependencies are ready. If missing or stale, use the project's locked install there when authorized. Never link back to the source installation.
- If the workspace is busy, let its owner finish. For interrupted operations or a suspicious package link, stop writes and inspect from the original checkout. Only after verifying all users and processes are idle, use `"$BW" recover "$name" --idle` for an interrupted operation. Inspect again before editing. Do not force removal or prune registrations.

## Finish

Run the project's applicable checks in the worktree. Report the absolute path, branch, test results and remaining edits. Leave the worktree available by default.

For requested cleanup, stop your processes and verify no other user is active. Inspect staged, unstaged, untracked and ignored files, including private package changes. From the original checkout preview `"$BW" remove "$name"`. If recorded packages block removal, first review them and preview with `--discard-packages`. If build output or other files Git ignores block it, preview with `--discard-ignored` and check every path it lists, since they can include `.env` files. Only repeat the reviewed command with `--confirm` when removal and any package loss are authorized. Never discard other files to make removal succeed. The branch remains.
