# MacBook Pro host: finish the move to QEMU

The Mac Studio and the 2018 MacBook Pro (`jakerobb-mbp`, `.9`) are meant to run `talos-worker-*` the same way: a QEMU
LaunchDaemon, [host-deploy](../../host-deploy.md), the `talos-vm-kick` helper, and an unattended FileVault unlock. The
code for the MBP is written (see [`../../mbp-worker-qemu.md`](../../mbp-worker-qemu.md): a QEMU build with no Homebrew,
a launcher shared with the Studio, the daemon plist and the host-deploy manifest). What is left is doing it:

- **Cutover.** Follow the runbook in `mbp-worker-qemu.md`: install host-deploy and `talos-vm-kick` on the MBP, move
  the UTM disk to `~/talos-vm/disk.qcow2`, run `scripts/mbp-worker/install.sh`, test a plain reboot (kexec may hang under
  HVF on x86 as it did on the Studio), and uncordon.
- **Studio re-install.** The launcher moved to `scripts/talos-vm-host/run-vm.sh` and the Studio's plist now carries the
  VM settings, so host-deploy will raise NEEDS_INSTALL for both on the Studio. The generated QEMU arguments are
  byte-identical, but installing restarts the VM: drain `talos-worker-studio` first, then run
  `scripts/studio-worker/install.sh`.
- **FileVault unlock for the MBP.** Not possible remotely: the Mac has no network at the FileVault screen (tested
  2026-11-27). The watchdog on rpi5-1 alerts instead (`UNLOCK_MODE=alert`,
  [`../../unlock-watchdog.md`](../../unlock-watchdog.md)). Left in place in case pre-boot SSH on Intel is tried
  later.
- **Retire UTM** once the VM has run on QEMU for a while: delete the `disk.qcow2.utm-backup` clone and the UTM VM.
