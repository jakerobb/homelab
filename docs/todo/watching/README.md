# Watching

Things we fixed or changed that should stay quiet, with a check that shows whether they're staying quiet. Unlike
[Future](../future/README.md) (waiting on something to happen), these are waiting for something *not* to happen again. The
daily upgrade checker ([`../../../.claude/skills/upgrade-checker/SKILL.md`](../../../.claude/skills/upgrade-checker/SKILL.md)) runs every
check below on every run, so each entry has to be something it can do on its own: a command, a clear healthy result, and a
clear "this is trouble" result. When an entry has stayed healthy long enough, or the thing it watches is gone, move it to
[Done](../done/README.md) or delete it.

One file per entry. Entry format: a `# ` title, then **Why**, **Check**, **Healthy**, **Trouble** and **Retire when**.

- [ESO 1Password wedged client (eso-restarter)](eso-1password-wedged-client.md)
- [UniFi Network app GC thrash on the CGFiber (47Net.lan)](unifi-network-app-gc-thrash.md)
- [UPS Tower stuck "Adopting" in UniFi](ups-tower-stuck-adopting-in-unifi.md)
