---
name: improvement-scout
description: The weekly improvement scout routine, run by the improvement-scout scheduled task. Finds bug fixes, performance, test, documentation and code-quality improvements across the five homelab repos and opens one todo-item PR per finding. Use only when the scheduled task or Jake asks for the improvement scout.
effort: xhigh
---

This skill exists to run the routine at `xhigh` effort (the frontmatter above). The routine itself lives in
`skills/improvement-scout/instructions.md`, and runs read it from `origin/main`, not from this checkout, which may be
on another branch.

Run `git -C /Users/jakerobb/dev/homelab fetch origin main`, then read the instructions with
`git -C /Users/jakerobb/dev/homelab show origin/main:skills/improvement-scout/instructions.md` (ignore the header above
the `---` line), and follow them exactly. If you can't read the file, stop and report that as the whole output; don't
improvise a routine from memory.
