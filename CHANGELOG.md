# @polarise/bloodwork

## 0.9.0-alpha.2

### Minor Changes

- `bw remove NAME --discard-ignored` removes a worktree that holds build output or other files Git ignores. The preview lists each path first. It still refuses untracked work, uncommitted edits and any separate repository inside those files.
  
  `bw recover` now says when there is nothing to recover instead of failing. The npm package has search keywords.

## 0.9.0-alpha.1

### Minor Changes

- First alpha. `bw add` opens a Git worktree with private, writable copies of installed packages on Apple silicon Macs. `bw pulse` lists managed worktrees, `--create-only` refuses a name already in use, and the npm package can set up Codex and Claude Code.
