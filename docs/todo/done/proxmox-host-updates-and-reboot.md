# Proxmox host updates and reboot (2026-12-17)

**Done.** The Proxmox host went from kernel 7.0.14-32 to 7.0.14-34 (PVE stays 9.3.1). Packages upgraded:
`libpve-network-api-perl`, `libpve-network-perl` (1.6.16), `libpve-rs-perl` (0.16.9), `proxmox-widget-toolkit`
(5.2.24), `proxmox-enterprise-support-keyring` (1.2), and nine Samba libraries from `trixie-security`. Nothing was
removed and no config files were prompted for. The pending `/var/run/reboot-required` (since 2026-12-09) is gone.

It ran the same way as the [RAM upgrade](../../studio-worker-and-ram-upgrade.md), without the hardware and TrueNAS
steps:
- backups: a Proxmox config backup, an etcd snapshot, and `data@pre-proxmox-upgrade-20261217`, taken after the
  scale-down
- ArgoCD stopped, every PVC workload scaled to zero
- restock-radar and ntfy moved to their stand-ins with `scripts/nas-outage/nas-outage.sh`
- `talos-worker-1` drained, HexOS and then the worker shut down
- `apt full-upgrade`, then the reboot

Both VMs started by themselves (`onboot: 1`), HexOS came back on TrueNAS 25.10.8 with both pools online, and
everything was handed back.

Timings, from the jump box's clock:
- restock-radar handed over at 21:13:16, after 5 seconds
- the host reboot took about a minute (21:14:39 to 21:15:40)
- restock-radar handed back at 21:19:24, after 11 seconds; the copy was done 2 seconds after the cycle ended

The stand-in polled throughout, so no store check was missed. Afterwards:
- every Deployment and StatefulSet matched the pre-outage replica counts
- every app was Synced and Healthy, with no CronJob left suspended
- no worker reported a read-only volume
- the only alerts were the Watchdog and a brief "[No data] Restock Radar stalled", which cleared within about
  10 minutes (see the runbook's step 3.9)
- SigNoz's ClickHouse needed scaling up by hand again
- the Healthchecks.io check wasn't paused, so it may have emailed during the window
