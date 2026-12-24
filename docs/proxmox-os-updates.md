# Proxmox host OS updates

The Proxmox host (`proxmox.lan`, PVE 9 on Debian 13 trixie) runs
talos-worker-1 and the HexOS VM. Until 2026-09-27 nothing
kept its packages up to date: the last `apt upgrade` was the 2026-09-13
install, and the 2026-09-27 check found 30 pending upgrades, 4 of them from
`trixie-security`.

It uses the same setup as rpi5-1 ([`rpi5-1-os-updates.md`](rpi5-1-os-updates.md)),
from the same [`scripts/unattended-upgrades/`](../scripts/unattended-upgrades/).

## What runs automatically

`unattended-upgrades` with Debian's `apt-daily`/`apt-daily-upgrade` timers,
limited to **Debian security** (`trixie-security`). It never reboots on its
own and never removes old kernels.

These stay manual, on purpose, so they can be timed:

- **Proxmox's own repo** (`pve-no-subscription`): PVE, QEMU, the
  `proxmox-kernel-*` kernels, Ceph client libraries. Upgrading these can
  restart VM-facing services, and a kernel only takes effect after a reboot,
  which takes both Talos workers and HexOS down together.
- **Debian point releases** (`trixie`, `trixie-updates`)

## Maintenance cadence

The manual updates are applied in a **monthly maintenance window**: a
`full-upgrade` and a reboot (decided 2026-12-18). Rebooting this host takes
HexOS down, and with it every Kubernetes PV, so it's done as rarely as is
safe. A script does it: see
[Proxmox maintenance window](proxmox-maintenance-window.md).
Monthly is safe enough because the security fixes that apply without a
reboot are already automatic, and the host's management interfaces aren't
reachable from the internet. Proxmox ships a kernel update every week or
two, so a monthly round batches two to four of them. Rebooting for each one
would mean a storage outage every week or two.

Go sooner, within a few days, for:

- a kernel fix for something remotely exploitable (the network stack, say)
- a KVM or QEMU fix for a VM escape
- a Proxmox release note that asks for a reboot

QEMU updates (`qemu-server`, `pve-qemu-kvm`) only reach a VM when that VM
restarts, which doesn't need a host reboot. The `pve-*` management packages
take effect when they're installed.

The daily upgrade checker
([`../.claude/skills/upgrade-checker/SKILL.md`](../.claude/skills/upgrade-checker/SKILL.md))
stays quiet about this host's pending updates for 30 days after it boots,
then reports maintenance as due.

## Install (done 2026-09-27)

The repo isn't cloned on the Proxmox host, and it has no `sudo` (everything
runs as root; `install.sh` handles that). Copy the directory over from
rpi5-1 and run it there. On rpi5-1:

```bash
tar c -C ~/dev/homelab/scripts unattended-upgrades | ssh proxmox 'rm -rf /root/uu && mkdir /root/uu && tar x -C /root/uu && /root/uu/unattended-upgrades/install.sh; rm -rf /root/uu'
```

The script ends with a dry run. Its "Allowed origins" line should list only
`codename=trixie-security,label=Debian-Security`.

## SSH from rpi5-1

rpi5-1 logs into the Proxmox host as root with `~/.ssh/id_ed25519_proxmox`,
via a `Host proxmox proxmox.lan` entry in rpi5-1's `~/.ssh/config`. The key
has no passphrase, so cron can use it. The public key was installed on the
Proxmox host (2026-09-27) with, on rpi5-1:

```bash
ssh-copy-id -i ~/.ssh/id_ed25519_proxmox.pub root@proxmox.lan
```

## Checking that it's working

rpi5-1 already has tested outbound mail ([`email-alerts.md`](email-alerts.md)),
and the Proxmox host's mail setup has never been checked, so the daily
[`check.sh`](../scripts/unattended-upgrades/check.sh) runs from rpi5-1's
cron (`homelab-unattended-upgrades-check-proxmox`), piped over SSH, and cron on rpi5-1 mails anything it prints to
stderr. That includes SSH itself failing, so an unreachable host also
produces a mail. Installed 2026-09-27 on rpi5-1; since then the job is
[`scripts/rpi5-cron/homelab-unattended-upgrades-check-proxmox`](../scripts/rpi5-cron/homelab-unattended-upgrades-check-proxmox)
([`cron-jobs.md`](cron-jobs.md)):

```bash
cd ~/dev/homelab && ./scripts/rpi5-cron/install.sh
```

To check by hand, on the Proxmox host:

```bash
apt list --upgradable 2>/dev/null | grep -c security
```

Expect 0, or a handful that are less than a day old. The run log is
`/var/log/unattended-upgrades/unattended-upgrades.log`.

## Manual upgrades

Prefer the [maintenance window script](proxmox-maintenance-window.md), which
stops everything that uses the NAS first. To upgrade by hand, on the Proxmox
host:

```bash
apt update && apt full-upgrade
```

If a new `proxmox-kernel-*` was installed, it needs a reboot, which takes
down talos-worker-1 and HexOS. Afterwards, confirm the host
actually rebooted with `uptime`, and that the worker is `Ready` in
`kubectl get nodes`.

### After a reboot: read-only iSCSI volumes

HexOS is `truenas.lan`, the democratic-csi `hexos-iscsi` backend, so a
Proxmox reboot also cuts storage to every PVC. Any volume that was mounted
on a node that stayed up (talos-worker-mbp, talos-worker-3 or talos-worker-studio,
since talos-worker-1 goes down with Proxmox) and got written to
during the outage aborts its ext4 journal and turns read-only. It doesn't
recover when HexOS comes back. Some pods crash-loop on it (Prometheus:
`read-only file system`), but others keep running and just fail every write
(on 2026-09-27, ClickHouse and signoz-0 were `Running` and read-only). So
"all pods Running" is not enough. Check, on rpi5-1:

```bash
for n in 34 35 36; do echo "$n:"; talosctl -n 192.168.102.$n dmesg | grep -E "EXT4-fs.*(aborted journal|read-only)"; done
```

The fix is to delete each affected pod. Once no pod on the node uses the
volume, the kubelet unmounts it, and the next mount replays the journal
(`EXT4-fs (sdX): recovery complete` in dmesg). Do one pod at a time and
check that it's writable again. For example:

```bash
kubectl -n signoz delete pod signoz-0
```

Pods on the rebooted workers themselves come back clean, since their mounts
are fresh. Old pods from those workers may linger as `Error` after their
replacements are running; clear them with:

```bash
kubectl delete pods -A --field-selector=status.phase=Failed
```

Draining the workers first doesn't help: iSCSI storage goes down
cluster-wide either way. Scaling the PVC-backed workloads down before the
reboot would avoid it, but ArgoCD self-heal (and the Prometheus and
ClickHouse operators) would scale them straight back up. Deleting the pods
afterwards is simpler.

## Resizing the Talos worker VM

Memory and CPU for talos-worker-1 are set in
[`../terraform/proxmox/talos-worker.tf`](../terraform/proxmox/talos-worker.tf),
which has `reboot_after_update = false`. Without that, the provider reboots
the worker, undrained, when an apply changes something like memory. With it,
a merge only stages the change, and it takes effect at the next full
stop/start. A reboot from inside Talos isn't enough.

Either merge first, or set the value live with `qm set` so the merge is a
no-op for it. Then roll the worker. On rpi5-1, for talos-worker-1 (VM 101 at
192.168.102.31):

```bash
kubectl drain talos-worker-1 --ignore-daemonsets --delete-emptydir-data --timeout=300s
```

```bash
ssh proxmox "qm set 101 --memory 16384 --cores 8 && qm shutdown 101 --timeout 180 && qm start 101"
```

Wait for the node to be `Ready`, confirm it cold-started with
`talosctl -n 192.168.102.31 read /proc/uptime` and has the new capacity with
`kubectl get node talos-worker-1 -o jsonpath='{.status.capacity.memory}'`,
then uncordon it and wait for all pods and apps to be healthy:

```bash
kubectl uncordon talos-worker-1
```

Drains are graceful, so iSCSI volumes detach cleanly and don't go read-only
the way they do when HexOS goes down.

On 2026-09-27 the two workers then in service went from 4 to 8 GiB this way,
in about a minute each, with no downtime. On 2026-11-04 the second worker was
removed and talos-worker-1 went to 16 GiB and 8 cores the same way. On
2026-12-04 the host went from 32 GB to 64 GB, with the VMs stopped (see
[`studio-worker-and-ram-upgrade.md`](studio-worker-and-ram-upgrade.md)
phase 3): talos-worker-1 now has 24 GiB and HexOS 32 GiB, 56 GiB of the
host's 61.5 GiB usable (62,985 MB; 1 GiB of the 64 is reserved for the
iGPU). Ballooning is off, so the VMs will eventually hold their full
allocation, and `free -m` on the host should settle at around 56 GiB used.
The host itself has about 5.5 GiB, so there's no room for a third VM.
