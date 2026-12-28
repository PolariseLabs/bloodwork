---
"@polarise/bloodwork": patch
---

`bw add` and `bw new` now share source files on disk when you use `--from` or `--branch` in a repository with committed symlinks, instead of writing a full copy. They also keep sharing when the original checkout is further behind the chosen commit.
