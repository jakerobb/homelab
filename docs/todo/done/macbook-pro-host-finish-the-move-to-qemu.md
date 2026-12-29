# MacBook Pro worker moved from UTM to QEMU (2026-12-28)

**Done.** `talos-worker-mbp` has run under QEMU, the same way as the Mac Studio's worker, since 2026-11-27. The setup is in
[`../../mbp-worker-qemu.md`](../../mbp-worker-qemu.md).

- **Cutover** (2026-11-27), with host-deploy, its heartbeat and `talos-vm-kick` installed on the MBP.
- **Reboot test.** Talos's kexec reboot works on this Mac, unlike on the Studio: the kernel logs show three (2026-12-16,
  2026-12-26 and 2026-12-27), each back within about 15 seconds.
- **Studio re-install** for the shared launcher.
- **FileVault unlock:** it can't be done remotely, because the Mac has no network at the FileVault screen (tested
  2026-11-27). The watchdog on rpi5-1 alerts instead (`UNLOCK_MODE=alert`,
  [`../../unlock-watchdog.md`](../../unlock-watchdog.md)).
- **UTM leftovers** (2026-12-28). After a month on QEMU, the cutover's backup disk and the old VM in UTM were deleted.
  That took the Mac from about 65 GB free to 112. The UTM app is still installed, on purpose.
