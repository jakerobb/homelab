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

**Unblocked 2026-12-14:** the maintainer replied on #74 (2026-12-13), agreed with the diagnosis, and merged
[yama6a/talos-raspberry-pi5#77](https://github.com/yama6a/talos-raspberry-pi5/pull/77) ("Turn off the mainline RP1
driver that boot-loops Pi 5 on 6.18.65+"), which also makes the build fail if a later change turns `CONFIG_MISC_RP1`
back on. The fix shipped in
[`v1.14.8-2`](https://github.com/yama6a/talos-raspberry-pi5/releases/tag/v1.14.8-2) (2026-12-13, Talos v1.14.8, kernel
6.18.67). `v1.14.8-1`, the same day, doesn't have it. #74 itself was still open on 2026-12-14. Upstream Talos v1.14.8
came out on 2026-12-09, so this is a full cluster upgrade to v1.14.8, per
[`../../../.claude/skills/rolling-node-change/SKILL.md`](../../../.claude/skills/rolling-node-change/SKILL.md).

**Next:** before trying `v1.14.8-2`, check its kernel config: extract `usr/install/arm64/vmlinuz.efi` from the image
and confirm `CONFIG_MISC_RP1` is not set (the README section says how it was done). Then try it on `talos-worker-3`
first, with a Pi OS SD card and the JetKVM at hand, before any control plane (take an etcd snapshot before those).
Once the Pis boot it, move the amd64 workers to v1.14.8 too, so the whole cluster is on one version, and update the
"leave every Pi 5 node on v1.14.5" note in the talos README.
