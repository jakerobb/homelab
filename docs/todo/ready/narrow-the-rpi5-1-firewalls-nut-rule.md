# Narrow the rpi5-1 firewall's NUT rule

**Priority:** medium

From the [2026-10-04 security review](security-areas-the-2026-10-04-review-didnt-cover.md).

The rpi5-1 host firewall has been enforcing since 2026-11-04 (see [`../../rpi5-1-firewall.md`](../../rpi5-1-firewall.md)).
Decide whether to narrow NUT (`:3493`) from the whole Server VLAN to the worker nodes, which is all that uses it. Jump-box OS
upgrade (Debian 12 to 13) is tracked in
[Jump box OS: Debian 12 (bookworm) -> 13 (trixie)](../future/jump-box-os-debian-12-bookworm-to-13-trixie.md).
