# Jump box OS: Debian 12 (bookworm) -> 13 (trixie)

**Waiting on:** bookworm LTS getting closer to its end (mid-2028), or a reason to move sooner. rpi5-1 runs Raspberry
Pi OS on bookworm, which is now `oldstable`. That's fine for now: unattended-upgrades applies Debian security fixes, and
bookworm LTS keeps publishing them until mid-2028 (see [`../../rpi5-1-os-updates.md`](../../rpi5-1-os-updates.md)).
The 2026-10-06 jump box swap moved the existing SSD onto the new 4GB Pi, so bookworm carried over unchanged. Decide
between a fresh trixie image plus restoring the jump-box tooling (Raspberry Pi's supported path, and a chance to confirm
the setup is reproducible from this repo), or staying on bookworm until closer to LTS end. No target date.
