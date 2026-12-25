# Install only the reviewed packages in the Proxmox window

[`proxmox-maintenance.py`](../../../scripts/proxmox-maintenance/proxmox-maintenance.py) says `start` "Installs what the last
`check` saw" ([line 11](../../../scripts/proxmox-maintenance/proxmox-maintenance.py#L11)), and the
[skill](../../../.claude/skills/proxmox-maintenance/SKILL.md) spends about 10 minutes between the two reviewing that list.
Nothing holds the script to it. `prepare` calls `check(refresh=False)`
([line 458](../../../scripts/proxmox-maintenance/proxmox-maintenance.py#L458)), which skips its own `apt-get update` but
works out the upgrade again from whatever package lists Proxmox has at that moment. Then it downloads and installs
that.

Proxmox refreshes those lists itself during the window. On the host:

```text
pve-daily-update.timer   OnCalendar=*-*-* 1:00   RandomizedDelaySec=5h   (any time from 1am to 6am)
apt-daily.timer          OnCalendar=*-*-* 6,18:00 RandomizedDelaySec=12h (any time)
```

`check` runs from 4:00 to 4:30 and `start` by 5:00. If either timer fires in between (a 10 to 30 minute gap against
those spreads: roughly one window a year), the window installs versions nobody reviewed: a new `pve-qemu-kvm`, or a `pve-manager`
minor release whose notes ask for a manual step. A kernel published in the meantime is still stopped by the 5-day age
check, which runs again in `prepare`. Nothing else is.

## Fix

Have `check` record what it found (the `updates` and `removals` it already returns) in the state directory, when it
did the refresh itself. In `prepare`, compare `pending()` with that record and abort, with nothing changed, if they
differ or there's no record, naming what's new. The report then says to run `check` again, and the skill can review
the new list and start again if there's still time, or skip until next Tuesday.

Installing pinned versions (`apt-get install pkg=version`) would also work, but a `full-upgrade` can pull in new
dependencies that the pin list wouldn't name, so aborting is simpler.

## Check

A new test in [`test_proxmox_maintenance.py`](../../../scripts/proxmox-maintenance/test_proxmox_maintenance.py) changes
the simulated `apt-get -s full-upgrade` output between `check` and `start`, and the run ends as `aborted`, with no
change command run and an email naming the new package. `start --force --dry-run` after an unchanged `check` still
goes ahead.
