# Proxmox maintenance window

Upgrades the Proxmox host and reboots it, about every four weeks, without anyone at the keyboard. The reboot takes HexOS
down, and with it every Kubernetes volume, so everything that uses one is stopped first and put back afterwards.
[Proxmox host OS updates](proxmox-os-updates.md) has the background: why monthly, and what updates itself.

**Status (2026-12-23):** built and tested against a simulation, and dry-run against the live cluster. It hasn't done a real
window, and nothing schedules it yet. What's left is in
[Rehearse and schedule the Proxmox maintenance window](todo/ready/rehearse-and-schedule-the-proxmox-maintenance-window.md).

## Who does what

- **[`proxmox-maintenance.py`](../scripts/proxmox-maintenance/proxmox-maintenance.py) does all the work**, on rpi5-1, as the
  systemd unit `proxmox-maintenance`. rpi5-1 stays up throughout. It doesn't depend on whatever started it, so a Claude
  session that dies halfway can't leave the cluster shut down.
- **[`nas-outage.sh`](../scripts/nas-outage/nas-outage.sh)**, called by that script, keeps restock-radar and ntfy running on
  temporary storage. See [the carve-out](studio-worker-and-ram-upgrade.md#the-restock-radar-and-ntfy-carve-out).
- **Claude supervises**, through the [`proxmox-maintenance` skill](../.claude/skills/proxmox-maintenance/SKILL.md): it reviews
  the pending packages, decides whether to go, starts the script, and checks the result.

## When it runs

A scheduled task tries every Tuesday at 4am, and most weeks finds nothing to do. It goes ahead only if:

- Proxmox last booted at least 27 days ago, so normally every fourth Tuesday. A reboot by hand restarts the clock.
- Something pending needs a restart: a kernel, QEMU, firmware or microcode.
- No pending kernel was published in the last 5 days, to let other people find the bad ones.
- The cluster is healthy: nodes Ready, apps Synced and Healthy, no warning or critical alerts, no leftovers from an earlier
  outage.
- The upgrade wouldn't remove any package, and no earlier run left a hold.

If any of these fails, it tries again the next Tuesday. It also refuses to start outside 4am to 5am on a Tuesday, because the
desktop app runs a missed task late, and that could take the house down mid-morning.

## What it does

1. **Prepare.** Repeats the checks, and stops if the pending packages aren't the ones the last `check` listed, so nothing
   gets installed that wasn't reviewed. (Proxmox refreshes its package lists daily on its own timers, which can fire between
   the two.) Then it downloads the packages, backs up Proxmox's config and etcd, and waits for backup jobs
   and CI runners to finish. A failure here stops the run with nothing changed.
2. **Stop workloads.** Stops ArgoCD's controller, records every replica count and CronJob in the namespaces that have
   volumes, then scales them to zero, Deployments (which include the operators) before StatefulSets. Moves restock-radar and
   ntfy to temporary storage.
3. **Power down.** Drains `talos-worker-1`, then shuts down it and HexOS.
4. **Upgrade and reboot.** It reboots only if the new kernel is fully installed and in the boot menu.
5. **Restore.** Waits for the NAS, uncordons the worker, restores the recorded replica counts and CronJobs, moves
   restock-radar and ntfy back, and starts ArgoCD last. ArgoCD would otherwise start the real restock-radar on its old
   database.
6. **Verify and report.** Compares everything with the record, checks for volumes that went read-only, and emails.

During the window, Home Assistant, Zigbee and Z-Wave devices, Scrypted and everything behind Authelia are down, and so is
alerting. The Healthchecks.io `Watchdog` check will email that its pings stopped, and again when they resume. That's
expected.

TrueNAS updates aren't included. They're installed from its UI.

## When something goes wrong

After any failure from step 2 on, the script goes straight to step 5, then leaves a **hold** that blocks further runs. The
email says which of these it is:

- **"had problems":** everything it stopped is running again. Find out why, then clear the hold.
- **"needs you":** something is still down, or the script is waiting for you. This one is also an urgent push.

| Situation | What to do |
|---|---|
| Proxmox didn't come back | On the KVM, pick the old kernel under Advanced options in the boot menu. The script keeps checking for a day and restores everything once the host answers |
| HexOS or the worker won't start | Fix it in the Proxmox UI. The script waits for this too |
| ArgoCD was left stopped | restock-radar couldn't be moved back. Find out why in the log, then `resume`. Don't start ArgoCD first: it would start the real restock-radar on an old database |
| The run was cut off (rpi5-1 rebooted) | `resume` |

Proxmox doesn't fall back to the old kernel by itself. `proxmox-boot-tool kernel pin --next-boot` looks like it would, but the
pin is only cleared by a successful boot.

On rpi5-1, what the last run did, and whether there's a hold:

```bash
~/bin/proxmox-maintenance.py status
```

The full log:

```bash
less ~/.local/state/proxmox-maintenance/maintenance.log
```

Finish restoring. This is safe to repeat, since it works from the actual state:

```bash
~/bin/proxmox-maintenance.py resume
```

Allow runs again:

```bash
~/bin/proxmox-maintenance.py clear-hold
```

## Running it by hand

On rpi5-1. `check` refreshes the package lists and says whether it would go ahead. Always run it first: `start` only installs
the packages that the last `check` listed. `--force` skips the due date and the kernel's age, but no other check:

```bash
~/bin/proxmox-maintenance.py check --force
```

Log everything it would do, without changing anything:

```bash
~/bin/proxmox-maintenance.py start --force --dry-run
```

Do it. It returns at once; follow the log:

```bash
~/bin/proxmox-maintenance.py start --force
```

## Setup

The [Compose auto-deploy](compose-deploy.md#host-scripts-outside-docker) copies both scripts to `~/bin/` on rpi5-1 within
about 5 minutes of a merge. Two things are set up once, by hand.

**The email recipient** (required: `check` blocks without it). On rpi5-1, with your address:

```bash
echo 'MAINTENANCE_MAIL_TO=you@example.com' | sudo tee /etc/default/proxmox-maintenance
```

**The heartbeat** (optional, recommended). Alerting is off during the window, so this is what notices a run that never
finishes. In [Healthchecks.io](https://healthchecks.io), add a check with a period of 45 days and a grace time of 2 hours.
The script pings `/start` when it begins stopping things, and Healthchecks.io emails if the finishing ping doesn't arrive
within the grace time. The period also catches windows that quietly stop happening. Then, in the repo on the Mac, put the
ping URL in a SOPS file with one `url:` key, and merge it:

```bash
sops scripts/secrets/healthchecks-proxmox-maintenance.sops.yaml
```

## Tests

`python3 -m unittest discover -s scripts/proxmox-maintenance`, also run by the PR lint check. They run the script against a
simulated homelab. For every command that changes something, they check that the cluster comes back if that command fails, and if
the script is killed just before or after it.
