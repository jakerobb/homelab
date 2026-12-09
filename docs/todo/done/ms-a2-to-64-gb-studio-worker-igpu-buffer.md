# MS-A2 to 64 GB, Studio worker, iGPU buffer (2026-12-04)

**Done.** The runbook is [`../../studio-worker-and-ram-upgrade.md`](../../studio-worker-and-ram-upgrade.md); all
three phases are complete. `talos-worker-studio` joined on 2026-11-06. On 2026-12-04 the MS-A2 went from 32 GB to 64 GB
(two passes of memtest86+, about 4 hours, no errors), Proxmox VE 9.2 to 9.3.1 (kernel 7.0.14-32), and TrueNAS 25.10.7
to 25.10.8. HexOS now has 32 GiB and `talos-worker-1` 24 GiB, the same as `talos-worker-mbp`, leaving about 5.5 GiB for
the host. The BIOS's UMA Frame buffer Size went from 2G to 1G (Advanced, AMD CBS, NBIO Common Options, GFX
Configuration), and `free -m` on the host went from 61,977 MB to 62,985 MB. The iGPU stays enabled for the HDMI
console. restock-radar and ntfy kept running through the outage on their stand-ins (`scripts/nas-outage/nas-outage.sh`),
with hand-overs of 5 and 11 seconds.
