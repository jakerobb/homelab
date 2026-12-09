# Proxmox config backup after the jump box swap

**Done (2026-10-07).** The first daily 03:00 backup after the swap moved rpi5-1's SSD to the new Pi landed:
`~pve-backup/backups/proxmox/proxmox-config-20261007-030001.tar.gz` sits alongside the earlier daily archives, so the
`pve-backup` user, its authorized key and the host key all carried over. See
[`../../proxmox-config-backup.md`](../../proxmox-config-backup.md).
