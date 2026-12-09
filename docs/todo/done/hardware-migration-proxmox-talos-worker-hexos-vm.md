# Hardware migration (SSD install, Proxmox, Talos worker, HexOS VM)

**Done (2026-09-18).** Originally a phased checklist in README.md (B2 backup, physical SSD install, Proxmox, Talos
worker join, HexOS VM); merged in here once complete. B2-backed up the 4TB P3 Plus, physically installed it and the 2TB
T500 into the MS-A2, installed Proxmox VE 9.2-1 to the original 1TB boot SSD (runbook:
[`../../proxmox-install.md`](../../proxmox-install.md)), joined two Talos worker VMs to the existing Pi control plane
via Terraform (`terraform/proxmox/talos-worker.tf`) — pivoting from BGP to Cilium L2 announcements along the way after
an unresolved UCG Fiber routing bug (see
"Ingress" below) — then built the HexOS VM with both new NVMes passed through via PCIe and a ~4TB pool (P3 Plus, with
the T500 ending up as a dedicated ZFS log device rather than striped capacity) with NFS/SMB shares (runbook:
[`../../hexos-install.md`](../../hexos-install.md)). Two loose ends from that checklist were tracked separately
rather than as part of this entry:
restoring the P3 Plus data from B2 (done, 2026-09-20) and the mail-alerting queue gap found along the way (done, 2026-09-25; see below).
