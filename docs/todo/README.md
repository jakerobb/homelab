# To do

The homelab's todo list, one item per file, in a directory per status. Move an item between directories as its status
changes (`git mv`), and keep each directory's README.md list in step. The docs site builds each directory's nav from its
files, in README order, so a new item shows up there even before it's added to the list.

- [Ready](ready/README.md): items available to be worked, in rough priority order.
- [Future](future/README.md): items blocked by something outside our control.
- [Watching](watching/README.md): fixed problems that should stay fixed, each with a check the daily upgrade checker runs.
- [Retired watches](retired-watches/README.md): watches that stayed quiet long enough to stop checking.
- [Hardware](hardware/README.md): planned physical changes, a mixture of ready- and future-style items.
- [Done](done/README.md): completed work, kept for reference.

Plans too big for one item live in [`../plans/`](../plans/nas-purchase/README.md).
