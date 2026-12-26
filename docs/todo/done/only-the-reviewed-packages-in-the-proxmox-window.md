# Only the reviewed packages in the Proxmox window (2026-12-26)

**Done.** [`proxmox-maintenance.py`](../../../scripts/proxmox-maintenance/proxmox-maintenance.py) `start` now installs only what
the last `check` listed. `start` used to work out the upgrade again from whatever package lists Proxmox had by then, and the host
refreshes those itself (`pve-daily-update.timer` between 1am and 6am, `apt-daily.timer` at any time). A refresh in the 10 to 30
minutes between the two would have installed versions nobody had reviewed. It would have happened in roughly one window a year.

- `check` records the pending updates and removals in `checked.json`, in the script's state directory, when it refreshes the
  lists.
- `prepare` compares them with what's pending, before the download and again after it, and aborts with nothing stopped if they
  differ or there's no record. The email names what changed. The later install step uses `--no-download`, so it can't pick up
  anything else.
- The [skill](../../../.claude/skills/proxmox-maintenance/SKILL.md) then checks and reviews again, once, if there's still time
  before 5am.

Installing pinned versions instead would also have worked, but a `full-upgrade` can pull in new dependencies that a list of pins
wouldn't name.
