# SSH hardening on rpi5-1 and free GitHub security features

**Done (2026-10-21).** From the 2026-10-04 review. `/etc/ssh/sshd_config.d/10-hardening.conf` on rpi5-1 sets
`PermitRootLogin no` and `X11Forwarding no` (key-only auth was already on). CodeQL's default setup, scanning the `actions`
language, is on for homelab, restock-radar, nut-relay, truenas-exporter and modbus-eth-controller. Homelab has a
[`../../../SECURITY.md`](../../../SECURITY.md) and private vulnerability reporting. The `$GITHUB_OUTPUT` quoting fix went into all four Go
apps' `docker-publish.yml`, and 29 merged remote branches were deleted from restock-radar, truenas-exporter and
modbus-eth-controller (kept: restock-radar's `hardening`, which has two commits no merged PR matches, and modbus's
Renovate branch with an open PR). "Automatically delete head branches" was already on in every repo.

Dependabot malware alerts were turned on by hand in all five repos (no API field for it), along with secret scanning on
nut-relay and push protection on nut-relay and restock-radar (2026-10-22).
