---
"@polarise/bloodwork": patch
---

`bw remove` now works after a worktree's branch was renamed or switched, and keeps the branch it is on. It still refuses when no branch is checked out, because those commits could be lost.
