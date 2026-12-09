# Talos control-plane installer & firmware fix

**Done.** Control-plane installer switched from the now-inactive `talos-rpi5/installer` to the maintained
`yama6a/talos-raspberry-pi5` fork (2026-09-17), then all 3 Pi5 control planes were upgraded past a Pi5-specific
U-Boot EFI-variable bug that blocked every normal `talosctl upgrade`, fixed with a custom `/bin/installer` image
that swaps the patched `u-boot.bin` directly rather than going through Talos's own (blocked) EFI-variable write
path. Full rationale, the dead ends ruled out first, and the reusable tooling for the next Talos bump are in
[`../../../talos/README.md`](../../../talos/README.md#pi-5-u-boot-fix) and
[`../../../talos/tools/uboot-fix/`](../../../talos/tools/uboot-fix/).
