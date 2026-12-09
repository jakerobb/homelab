# Pi 5 Talos upgrades past v1.14.5 (fork v1.14.7 builds break boot)

**Waiting on:** a fork build that boots, from
[yama6a/talos-raspberry-pi5#74](https://github.com/yama6a/talos-raspberry-pi5/issues/74) (reported 2026-12-03).
Both `v1.14.7-1` (2026-11-25) and `v1.14.7-2` (2026-12-04) left `talos-worker-3` unbootable with no network or disk; it
was recovered both times and is back on v1.14.5. The three control planes stay on v1.14.5 too; the amd64 workers are on
v1.14.7. The 2026-12-04 diagnosis is in
[`../../../talos/README.md`](../../../talos/README.md#pi-5-fork-v1147-1-breaks-boot): the v1.14.7 kernel resets right after the
upstream `rp1_pci` driver (`CONFIG_MISC_RP1`) enables RP1, and the fork builds that driver in, but Raspberry Pi's own
`bcm2712_defconfig` doesn't.

**Status as of 2026-12-08:** the findings are posted on #74 (2026-12-07). The comment covers the boot trace, the
kernel config, `bc01e7408d8a` ("misc: rp1: clear chained IRQ handlers on teardown") as the leading suspect, and why
the NVMe also disappears: the new `pcie1_3v3` regulator is switched by an RP1 GPIO. It also gives the recovery steps,
suggests building with `CONFIG_MISC_RP1` off, and offers to test such a build. One other user (freddag, 2026-12-04)
reports that a clean NVMe install on a Pi 5 fails the same way. The maintainer hasn't replied, the issue is still
open with no labels, and `v1.14.7-2` is still the fork's latest release.

**To check:** `gh issue view 74 -R yama6a/talos-raspberry-pi5 --comments` and
`gh release list -R yama6a/talos-raspberry-pi5 --limit 5`. A rebuild alone isn't enough (`-2` was one, and failed): wait
for a release that says it fixes the RP1 boot reset, for example by disabling `CONFIG_MISC_RP1`. Before trying one, check
its kernel config: extract `usr/install/arm64/vmlinuz.efi` from the image and read the embedded config (the README
section says how it was done). Then try it on `talos-worker-3` first, with a Pi OS SD card and the JetKVM at hand,
before any control plane (take an etcd snapshot before those). No target date; this depends on upstream.
