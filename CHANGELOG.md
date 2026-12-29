# @polarise/bloodwork

## 0.9.0-alpha.4

### Patch Changes

- 21bdcc2: `bw remove` now works after a worktree's branch was renamed or switched, and keeps the branch it is on. It still refuses when no branch is checked out, because those commits could be lost.

## 0.9.0-alpha.3

### Patch Changes

- 605aa94: `bw add` and `bw new` now share source files on disk when you use `--from` or `--branch` in a repository with committed symlinks, instead of writing a full copy. They also keep sharing when the original checkout is further behind the chosen commit.

## 0.9.0-alpha.2

### Minor Changes

- `bw remove NAME --discard-ignored` removes a worktree that holds build output or other files Git ignores. The preview lists each path first. It still refuses untracked work, uncommitted edits and any separate repository inside those files.
  
  `bw recover` now says when there is nothing to recover instead of failing. The npm package has search keywords.

## 0.9.0-alpha.1

### Minor Changes

- First alpha. `bw add` opens a Git worktree with private, writable copies of installed packages on Apple silicon Macs. `bw pulse` lists managed worktrees, `--create-only` refuses a name already in use, and the npm package can set up Codex and Claude Code.
