# Talos v1.14.8 on every node, Pi 5 boot fixed (2026-12-16)

**Done.** All seven nodes run Talos v1.14.8 (kernel 6.18.67), ending the version split that started on 2026-11-25. Until
then the Pi 5 nodes were stuck on v1.14.5 and the amd64 workers were on v1.14.7. Each fork build that tried to move the
Pis past v1.14.5 left `talos-worker-3` unbootable. The fix came from the fork's maintainer, in
[yama6a/talos-raspberry-pi5#74](https://github.com/yama6a/talos-raspberry-pi5/issues/74). The details are in
[`../../../talos/README.md`](../../../talos/README.md#pi-5-fork-v1147-1-breaks-boot).

## What broke, and what fixed it

| Fork build | On `talos-worker-3` | Cause | Fix |
|---|---|---|---|
| `v1.14.7-1` (2026-11-25), `v1.14.7-2` (2026-12-04) | Hard reset at `rp1_pci`, no NIC or disk | The kernel builds in the mainline `rp1_pci` driver (`CONFIG_MISC_RP1`), which fails against Raspberry Pi's device trees and, from 6.18.65, resets the board | [#77](https://github.com/yama6a/talos-raspberry-pi5/pull/77), in `v1.14.8-2` |
| `v1.14.8-2` (2026-12-14) | NIC up, but no NVMe, so maintenance mode | Stock Talos's PCI slot power driver (`CONFIG_PCI_PWRCTRL`) and the new `pcie1_3v3` regulator: the NVMe host bridge stopped without enumerating | [#79](https://github.com/yama6a/talos-raspberry-pi5/pull/79), in `v1.14.8-3` |
| `v1.14.8-3` (2026-12-15) | Boots, NVMe and NIC up | | |

After each failure, `talos-worker-3` was recovered from a Pi OS SD card and went back to v1.14.5.

## The rollout (2026-12-16)

The procedure was [`../../../.claude/skills/rolling-node-change/SKILL.md`](../../../.claude/skills/rolling-node-change/SKILL.md),
one node at a time, with an etcd snapshot taken first.

- **`talos-worker-3`:** the plain `v1.14.8-3` image (pinned by digest, `sha256:c55d602e…`), with its stock U-Boot
  2026.10, as the maintainer asked. That works on this node because it boots through GRUB, which needs no EFI
  variables. Before the upgrade, the image's kernel config was checked: `# CONFIG_MISC_RP1 is not set`,
  `CONFIG_MFD_RP1=y`, `# CONFIG_PCI_PWRCTRL_SLOT is not set`.
- **Control planes** (cp-1, cp-2, cp-3, in that order): a combined image of `v1.14.8-3` with the `hive.2` `u-boot.bin`.
  They boot through systemd-boot, which needs writable EFI variables. U-Boot 2026.10 in `-3` still lacks
  `CONFIG_EFI_RT_VOLATILE_STORE`: the binary has no `VarToFile` or `RTStorageVolatile` strings. Each logged
  `updating EFI variables` and came back on v1.14.8. etcd moved to 3.7.4 on all three, and leadership passed from cp-3
  to cp-1.
- **Amd64 workers:** worker-1, worker-mbp, then worker-studio (`--reboot-mode powercycle`), each from its Image Factory
  schematic at `v1.14.8`. `.machine.install.image` was patched to match on each.

Nothing needed a retry. After the control-plane reboots, `etcdHighNumberOfFailedGRPCRequests` fired for a few minutes.
Every failure was `Unavailable` on long-lived Watch, LeaseKeepAlive and RangeStream calls cut by the restarts, and it
cleared without action.

## Side effect: PCIe Gen3

The fork's images default to PCIe Gen3 since `v1.14.8-1`, which came from the community overlay, not as a deliberate
choice. All four Pis now link the NVMe at `8.0 GT/s PCIe x1`, where they used `5.0 GT/s` before. That roughly doubles
the link's ceiling for sequential transfers, from about 500 MB/s to about 985 MB/s, but changes little for small random
I/O and fsync latency, which is most of what etcd and these workloads do. Gen3 isn't officially supported on the Pi 5;
the maintainer is soak-testing it and plans to go back to Gen2 if it causes trouble. If PCIe, NVMe or filesystem errors
show up on a Pi, suspect this first.
