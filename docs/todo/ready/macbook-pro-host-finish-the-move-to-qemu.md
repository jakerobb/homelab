# MacBook Pro host: finish the move to QEMU

`talos-worker-mbp` has run under QEMU, the same way as the Mac Studio's worker, since 2026-11-27 (see
[`../../mbp-worker-qemu.md`](../../mbp-worker-qemu.md)). One step is left.

**Retire UTM.** The VM has run on QEMU for a month, through three Talos upgrades. The UTM leftovers on the MBP, checked
2026-12-28:

- `~/talos-vm/disk.qcow2.utm-backup`, the rollback clone from the cutover. It's 61 GB, but it shares whatever hasn't
  changed since with the live disk, so deleting it frees less than that. The host has about 65 GB free, and
  `MacHostDiskSpaceLow` warns below 40.
- The `talos-worker-mbp` VM in UTM. Its disk was moved out at the cutover, so only its settings are left.
- `/Applications/UTM.app`, if nothing else needs it.

Deleting the clone can't be undone. Don't touch `disk.qcow2` next to it: that's the running node.

## Already done

- **Cutover** (2026-11-27), with host-deploy, its heartbeat and `talos-vm-kick` installed on the MBP.
- **Reboot test.** Talos's kexec reboot works on this Mac, unlike on the Studio: the kernel logs show three (2026-12-16,
  2026-12-26 and 2026-12-27), each back within about 15 seconds.
- **Studio re-install** for the shared launcher.
- **FileVault unlock:** it can't be done remotely, because the Mac has no network at the FileVault screen (tested
  2026-11-27). The watchdog on rpi5-1 alerts instead (`UNLOCK_MODE=alert`,
  [`../../unlock-watchdog.md`](../../unlock-watchdog.md)).
