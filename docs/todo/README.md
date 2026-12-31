# To do

The homelab's todo list, one item per file, in a directory per status. To change an item's status, `git mv` it to the
other directory and fix any links to it. There's no index to update: GitHub lists the files, and the docs site builds its
nav from them.

- [Ready](ready/): items available to be worked, each its own effort. A `**Priority:** high`, `medium` or `low` line under
  the title sets its place on the docs site; items without one come last.
- [Future](future/): items waiting on something outside our control, such as an upstream release, a date, or a
  precondition that hasn't happened. Each says what it's waiting on. Once that clears, it moves to Ready.
- [Watching](watching/): fixed problems that should stay fixed. The daily
  [upgrade checker](../../.claude/skills/upgrade-checker/SKILL.md) runs every entry's check on every run, so each has to be
  something it can do on its own. Entries have five parts: **Why**, **Check**, **Healthy**, **Trouble** and
  **Retire when**.
- [Retired watches](retired-watches/): watches that stayed quiet long enough to stop checking. Each starts with a
  `**Retired YYYY-MM-DD**` note saying why, and keeps its check in case the problem comes back. If the thing being watched
  is gone, delete the entry instead.
- [Hardware](hardware/): planned physical changes, a mixture of ready- and future-style items. The NAS replacement has its
  own plan, in [NAS purchase](../plans/nas-purchase/README.md).
- [Done](done/): completed work, kept for reference: what was decided, why, and where the resulting configuration lives.
  Each has its completion date in the title or a `**Done (YYYY-MM-DD).**` note, which sorts it on the docs site.

Plans too big for one item live in [`../plans/`](../plans/nas-purchase/README.md).
