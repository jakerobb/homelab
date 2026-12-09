# Jump box swap (4GB Pi becomes rpi5-1; the 16GB Pi becomes talos-worker-3)

**Done (2026-10-06).** The 1TB SSD that holds rpi5-1's OS and data moved to a new 4GB Raspberry Pi 5, which kept the name
`rpi5-1`, the SSH host keys, `.2`, the cron jobs and the secrets. The old 16GB Pi got a fresh 256GB NVMe and joined as
`talos-worker-3` (`.35`). Runbook, with the real timeline and gotchas folded in:
[`../../jump-box-swap.md`](../../jump-box-swap.md). Worker details:
[`../../../talos/README.md`](../../../talos/README.md#additional-worker-talos-worker-3-added-2026-10-06).

- **Prep (2026-10-01 to 10-05):** the last Compose workloads (Home Assistant, change-detection and browserless and the
  rest) moved to the cluster, leaving `unbound`, `telegraf`, `vector` and `nut-upsd`. Every VLAN but Guest got the
  in-cluster Unbound (`.130`) first and `.2` second; a three-minute `docker stop unbound` rehearsal showed no impact.
  `validate.sh` now TCP-probes LoadBalancer ports instead of assuming HTTP, and the NIC watchdog DaemonSet selects on
  `kubernetes.io/arch: arm64`. All 74 cluster images were checked for arm64 builds.
- **The worker image:** the yama6a Pi 5 `v1.14.2-1` raw image with the fixed U-Boot (`hive.2`) already swapped in on
  its EFI partition, written from the new Pi booted from an SD card (the Mac in use blocks external storage), and
  test-booted in Talos maintenance mode before the window. It doesn't need the U-Boot fix tooling before its first
  upgrade, though upgrades still need `--image` with a combined image.
- **EEPROM boot order on all the Pis involved:** `0xf641` (SD, USB, NVMe), so a bootable SD card or USB stick can
  override the SSD.
- **The window:** shut down 11:38, worker joined 15:08 (about 3.5 hours, mostly rebuilding the two Pis; the HATs,
  standoffs, headers and coolers all had to move, since the 1TB is a 2280 and the new Pi's HAT only takes 2242).
  Gotchas: UniFi won't assign an IP that's in use, so the old Pi went to a temporary `.5` first; a MAC filter on the new
  Pi's switch port; `rpi5-1.lan` follows the reservation, so use IPs until both Pis are on their final addresses.
- **Verified after:** UPS data via USB and NUT, a Terraform plan and apply on the GitHub runner, a delivered test email
  through the Brevo relay, Telegraf and Vector flowing into SigNoz, etcd snapshot and B2 copy, and all 7 nodes Ready.
- **`KubeMemoryOvercommit` mute removed:** `talos-worker-3` adds ~15GiB allocatable, so `mbp` is no longer the
  dominant node. Total requests sit ~9.5GiB under what's left after losing the largest node, and the alert is inactive
  in Prometheus. The `null`-receiver route (added 2026-09-25) is gone, so it notifies again.
- **In-cluster Unbound on the Server VLAN (2026-10-05):** `192.168.102.130` added to the Server VLAN's DHCP next to
  `.2`, after it ran on the Trusted VLAN since 2026-09-30. Working well. Talos nodes still ignore DHCP DNS (pinned to
  `.2` and `1.1.1.1`).
- **Host cleanup:** the Wi-Fi interface (`wlan0`, `.3`) and its watchdog are gone, along with Bluetooth and avahi, and
  about 31G of old files were moved to TrueNAS (`/mnt/data/shared/bw-mbp/from-rpi5-1/`, verified by hash) or deleted,
  taking the Pi's SSD from 52G to 22G used. The
  SigNoz packet-loss alert and Telegraf now watch only `.2`. Unbound query logging, switched on temporarily to find
  stragglers, reset to off with the restart.
