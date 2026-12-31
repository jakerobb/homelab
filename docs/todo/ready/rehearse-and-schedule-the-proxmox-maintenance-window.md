# Rehearse and schedule the Proxmox maintenance window

**Priority:** high

[`proxmox-maintenance.py`](../../../scripts/proxmox-maintenance/proxmox-maintenance.py) and its skill are written, but have only run
against a simulation and in dry runs. See [Proxmox maintenance window](../../proxmox-maintenance-window.md).

1. Do the one-time [setup](../../proxmox-maintenance-window.md#setup): the email recipient and the Healthchecks.io check.
2. **Rehearse the script.** `start --force` on rpi5-1, with Jake watching the log. A real window: storage and Home Assistant
   go down. Needs something pending to be worth it, but works without.
3. **Rehearse the skill** with `/proxmox-maintenance`, to find the permission prompts that would stall it at 4am.
4. **Kill the Claude session midway** through a run, and check that everything comes back anyway.
5. **Schedule it.** Create a scheduled task on the Mac Studio with the cron expression `0 4 * * 2` and this prompt, and note
   the date in the page's status paragraph:

   > Automated run of the Proxmox maintenance window. The full instructions are the `proxmox-maintenance` skill in the
   > homelab repo. Only Jake can invoke that skill, so read it as a file instead. Run
   > `git -C /Users/jakerobb/dev/homelab fetch origin main`, then
   > `git -C /Users/jakerobb/dev/homelab show origin/main:.claude/skills/proxmox-maintenance/SKILL.md`, and follow it exactly.
   > This is a scheduled run. If you can't read the file, stop and report that; don't improvise.

6. After the first real scheduled window, move this to [done](../done/).
