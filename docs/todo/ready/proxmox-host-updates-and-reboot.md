# Proxmox host updates and reboot

**Found 2026-12-17** by the daily upgrade checker. The Proxmox host has updates waiting that unattended-upgrades
deliberately leaves alone (it applies only `trixie-security`; see
[`../../proxmox-os-updates.md`](../../proxmox-os-updates.md)):

- `proxmox-kernel-7.0` 7.0.14-32 → 7.0.14-34 (running kernel: `7.0.14-32-pve`)
- `libpve-network-api-perl` and `libpve-network-perl` 1.6.15 → 1.6.16
- `libpve-rs-perl` 0.16.8 → 0.16.9
- `proxmox-widget-toolkit` 5.2.23 → 5.2.24

It already wants a reboot regardless: `/var/run/reboot-required` has been there since 2026-12-09 (for a `dbus` security
update). Uptime was 12 days on 2026-12-17, on PVE 9.3.1.

## Plan

The reboot takes down both VMs on the host, `talos-worker-1` and `hexos`, and with HexOS goes the storage for every
PVC in the cluster. Pick a time when a few minutes of that is fine, and avoid 03:00–03:30 (the Proxmox and etcd backups).

1. Re-run `apt list --upgradable` on the host first: more may have arrived by then.
2. Follow [Manual upgrades](../../proxmox-os-updates.md#manual-upgrades): `apt update && apt full-upgrade`, then
   reboot. Confirm with `uptime` that it actually rebooted, and that `uname -r` shows the new kernel.
3. Wait for `talos-worker-1` to be `Ready` and HexOS to serve iSCSI again.
4. Do [After a reboot: read-only iSCSI volumes](../../proxmox-os-updates.md#after-a-reboot-read-only-iscsi-volumes).
   Volumes mounted on nodes that stayed up and were written to during the outage turn read-only and stay that way,
   while their pods keep showing `Running`. The fix is to delete each affected pod.

## Check

`apt list --upgradable` on the host shows nothing but fresh security updates, `/var/run/reboot-required` is gone,
`kubectl get nodes` is all `Ready`, and the read-only dmesg check finds nothing on any surviving worker.
