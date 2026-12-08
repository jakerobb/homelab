# FUTURE

Things we can't act on yet because they're waiting on something outside our control — an upstream release, a
stability/time window, or a precondition that hasn't happened. Check back here periodically; once an item's dependency
clears, move it into the active backlog as regular actionable work.

## HexOS B2 backup bucket deletion

**Waiting on:** local *redundant* storage for that data. The HexOS pool (`data`) is a single 4TB SSD (the P3 Plus) with the 2TB T500 as a
separate ZFS log device, so there is no redundancy: the B2 bucket is currently the only second copy of the restored P3
Plus data, and losing that one SSD would otherwise lose it. The restore itself is done and `rclone check`-verified (0 differences, 318821 files) as of 2026-09-20. Elapsed
time doesn't change this: a month of the pool staying healthy (reached 2026-10-20) doesn't make a single-disk pool safe.
**Delete the bucket only once the data also lives on redundant local storage** (for example, the replacement NAS
hardware with a mirrored or RAID-Z layout), and re-run `rclone check` against the new copy first. No target date.

## Authelia RBAC group/role mapping

**Waiting on:** a second real Authelia user. Right now anyone who authenticates gets whatever ArgoCD's default policy
grants, which is fine with a single user — but worth building real group/role mapping (`argocd-rbac-cm`) before that
stops being true. No target date — this depends on a new user showing up, not on elapsed time.

## InfluxDB 2.x pin → 3.x

**Waiting on:** NetworkOptimizer no longer depending on Flux
([Ozark-Connect/NetworkOptimizer](https://github.com/Ozark-Connect/NetworkOptimizer)). Its InfluxDB
([`../manifests/network-optimizer/influxdb-deployment.yaml`](../manifests/network-optimizer/influxdb-deployment.yaml))
is held below 3.0 by an `allowedVersions: "<3"` rule in [`../renovate.json`](../renovate.json), because every query the
app makes is Flux (all in `MonitoringInfluxClient.cs`), and InfluxDB 3 dropped Flux for SQL and InfluxQL. When upstream
moves to SQL or InfluxQL, remove that rule and plan the 2.x → 3.x data migration; 3.x doesn't read 2.x's storage
directly.

## democratic-csi on TrueNAS's JSON-RPC API (hold HexOS/TrueNAS below 26.x)

**Waiting on:** a democratic-csi release that talks to TrueNAS over the JSON-RPC 2.0 WebSocket API
([democratic-csi/democratic-csi#509](https://github.com/democratic-csi/democratic-csi/issues/509)). Both drivers
(`freenas-api-iscsi` and `freenas-api-nfs`, v1.9.5) use the REST API, which TrueNAS 26.04 removes. Until then,
**don't let HexOS move TrueNAS past 25.10**: every `hexos-iscsi` and NFS volume would stop provisioning, attaching and
resizing. TrueNAS's "deprecated REST API was used" alert comes from democratic-csi. As of 2026-09-29, TrueNAS's
audit log showed its API key as the only REST caller (`midclt call audit.query` as `jake`, filtering on
`service_data.protocol == LEGACY_REST`). The IP in the alert is whichever worker runs the controller pods. The
maintainer said on 2026-09-14 that work was starting, and plans to drop REST and require TrueNAS 26.x, so the
driver upgrade and the TrueNAS upgrade will likely have to happen together. If it stalls, alternatives are
[truenas/truenas-csi](https://github.com/truenas/truenas-csi) (official) and
[fenio/tns-csi](https://github.com/fenio/tns-csi). While doing this, also replace the `democratic-csi` API key. It
belongs to `truenas_admin`, so it has full admin rights; give it a dedicated user with only the roles the driver
needs. The key goes into
[`../manifests/external-secrets-config/democratic-csi.yaml`](../manifests/external-secrets-config/democratic-csi.yaml)
and `democratic-csi-nfs.yaml` from 1Password.

## Revisit the parked domains

**Waiting on:** the next renewal cycle. The 15 domains moved to Cloudflare on 2026-09-26 are parked (no web records,
"sends no mail" records, [`../terraform/cloudflare/parked.tf`](../terraform/cloudflare/parked.tf)) and will auto-renew
at Cloudflare. **Revisit on or after 2027-11-01**, before the earliest renewal (`modyourcamaro.com`, around 2027-12-05
now that the transfer added a year). For each one, decide: keep holding it, actually build the thing, or let it lapse
(turn off auto-renew in the Cloudflare dashboard and remove it from `parked.tf`). What each one was for is in
[`DONE.md`](DONE.md#domains-hover---cloudflare).
`yourwebsiteisterrible.com` is the one with a live idea: a blog about terrible web UX and how to fix it, maybe with a
sister site `yourappisterrible.com` (not registered yet) for mobile apps.

## Jump box OS: Debian 12 (bookworm) -> 13 (trixie)

**Waiting on:** bookworm LTS getting closer to its end (mid-2028), or a reason to move sooner. rpi5-1 runs Raspberry
Pi OS on bookworm, which is now `oldstable`. That's fine for now: unattended-upgrades applies Debian security fixes, and
bookworm LTS keeps publishing them until mid-2028 (see [`../docs/rpi5-1-os-updates.md`](../docs/rpi5-1-os-updates.md)).
The 2026-10-06 jump box swap moved the existing SSD onto the new 4GB Pi, so bookworm carried over unchanged. Decide
between a fresh trixie image plus restoring the jump-box tooling (Raspberry Pi's supported path, and a chance to confirm
the setup is reproducible from this repo), or staying on bookworm until closer to LTS end. No target date.

## Close the Hover account

**Waiting on:** the two dropped domains lapsing at Hover (auto-renew is off): `commaspacebitch.com` on 2026-12-18 and
`soleman.ski` on 2027-09-23. Everything else has moved to Cloudflare (see [`DONE.md`](DONE.md#domains-hover---cloudflare)).
**Close it on or after 2027-09-24**, or sooner if leftover domains don't matter. The `jake@jakerobb.dev` forward still
listed there is unused (mail goes through Cloudflare now) and can just be deleted.

## ESO 1Password wedged-client fix

**Waiting on:** an upstream fix for [external-secrets/external-secrets#6941](https://github.com/external-secrets/external-secrets/issues/6941)
(the `onepasswordSDK` provider never recreates its cached client after a transient network error wedges the WASM
instance, so every ExternalSecret fails with `wasm error: out of bounds memory access` until the pod restarts), which
in turn depends on the SDK bug 1Password/onepassword-sdk-go#288. It hit us on 2026-09-30 after a DNS blip. Renovate will
eventually bump the chart, but won't flag that the fix is in it, so check the issue's status. Once it's closed and the
running ESO version contains the fix, remove `manifests/eso-restarter/` (and its Application, and its entry in
`manifests/ntfy/networkpolicy.yaml` and `docs-site/mkdocs.yml`) and the `wasm error` text from the
`ExternalSecretNotSynced` alert in `manifests/external-secrets-config/prometheusrule.yaml`. No target date; this depends
on upstream, not elapsed time.

## Follow up on the 1Password SDK stack-leak reports

**Waiting on:** maintainer feedback, from either repo. No target date. We found the root cause of the ESO wedge above
(2026-10-06) and reported it twice:
[1Password/onepassword-sdk-go#288](https://github.com/1Password/onepassword-sdk-go/issues/288) (a comment with a repro
and the cause, plus a follow-up pointing at go-sdk) and
[extism/go-sdk#102](https://github.com/extism/go-sdk/issues/102) (the root fix). In short: when a request fails inside
Extism go-sdk's `http_request` host function (a network error, or a context deadline or cancellation), it calls
`panic(err)`, and the guest's wasm stack pointer is never restored. Each failure leaks ~51KiB of the core's 1MiB shadow
stack, so after 20 failures every call on that process-wide instance fails with `wasm error: out of bounds memory
access`, permanently. Not a heap leak: guest memory, Go heap and RSS stay flat, and our own ESO's memory stayed flat
through an 8-hour wedge. The `dyegoe` memory growth reported in #288 is unexplained. A four-line experiment (return an
empty response with status 0 instead of panicking) fixed it, including the deadline and cancellation path.

When either repo answers:
- **extism/go-sdk#102:** if the maintainers pick a direction, write the PR with a regression test. Surface the real
  error to the guest (the experiment discards it), and check what other PDKs do with a status-0 response. go-sdk's last
  commit and release were spring 2025, so don't expect a quick merge.
- **onepassword-sdk-go#288:** if they'd take it, propose treating a wasm trap as fatal for the instance (rebuild the
  plugin and re-init live clients from their saved configs). The `runtime.SetFinalizer` release of a client ID needs a
  generation counter, or a finalizer firing after a rebuild would release another client's ID. Weaker case now that the
  panic fix also covers deadlines; it's belt and braces for traps we haven't seen.
- **Either lands in a release:** then do what the ESO item above says (confirm the running ESO version has it, then
  remove `manifests/eso-restarter/` and the alert text), and delete this item.
- **Meanwhile:** `manifests/eso-restarter/` restarts ESO automatically on the wedge signature, and the daily check in
  [`WATCHING.md`](WATCHING.md) tells us when it fires. After the first real wedge, review how the detection and notices behaved and
  note the outcome in [`DONE.md`](DONE.md).
- **Fork decision:** due since 2026-12-01; now in [`READY.md`](READY.md) ("Decide whether to fork go-sdk and the
  1Password SDK").

## Remove restock-radar's `npm <12` Renovate constraint

**Waiting on:** a fixed npm 12 release. npm 12 defaults `allow-remote` to `none`, and `npm install --package-lock-only`
(what Renovate runs for lockfile updates) wrongly refuses registry tarballs of packages that declare
`bundleDependencies`, such as Tailwind 4's `@tailwindcss/oxide-wasm32-wasi`, with `EALLOWREMOTE`. It's tracked in
[npm/cli#9800](https://github.com/npm/cli/issues/9800); the candidate fixes are
[#9818](https://github.com/npm/cli/pull/9818) and [#9819](https://github.com/npm/cli/pull/9819), both open and
unreviewed as of 2026-10-21. It still reproduced on npm 12.2.1, the latest release then. Until it's fixed,
`restock-radar`'s `renovate.json` caps Renovate's npm at `<12` (`constraints.npm`), with a package rule so Renovate
doesn't open a PR to raise that cap. Real installs and CI are unaffected (they skip the package, and Node 24 ships
npm 11).

**To check:** whether #9800 is closed and which npm release has the fix. Then verify it in a scratch directory:
`echo '{"name":"repro","version":"1.0.0","dependencies":{"@tailwindcss/oxide":"4.3.3"}}' > package.json`, then
`npx -p node@24 -p npm@<fixed version> -- npm install --package-lock-only`. If it succeeds, remove the `constraints`
block and the `renovate-config` package rule from `restock-radar`'s `renovate.json`, and delete this item. No target
date; this depends on upstream.

## Pi 5 Talos upgrades past v1.14.5 (fork v1.14.7 builds break boot)

**Waiting on:** a fork build that boots, from
[yama6a/talos-raspberry-pi5#74](https://github.com/yama6a/talos-raspberry-pi5/issues/74) (reported 2026-12-03).
Both `v1.14.7-1` (2026-11-25) and `v1.14.7-2` (2026-12-04) left `talos-worker-3` unbootable with no network or disk; it
was recovered both times and is back on v1.14.5. The three control planes stay on v1.14.5 too; the amd64 workers are on
v1.14.7. The 2026-12-04 diagnosis is in
[`../talos/README.md`](../talos/README.md#pi-5-fork-v1147-1-breaks-boot): the v1.14.7 kernel resets right after the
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

## Upstream fix for CronJob "object has been modified" log noise

**Waiting on:** review and merge of [kubernetes/kubernetes#144785](https://github.com/kubernetes/kubernetes/pull/144785)
(our PR, opened 2026-12-08), which fixes [kubernetes/kubernetes#144783](https://github.com/kubernetes/kubernetes/issues/144783)
(our issue). `kube-controller-manager` logs `error syncing CronJobController <ns>/<name>, requeuing: Operation cannot be
fulfilled on cronjobs.batch ... the object has been modified` a few seconds after a fraction of CronJob runs, about 80 a
day for `eso-restarter` and one per run or so for the daily ones. It's harmless: after the controller deletes an old Job
for the history limit and writes the CronJob status, the requeue from that delete can read a CronJob from the informer
cache that doesn't have the write yet, so it sends the same status update again with a stale `resourceVersion` and gets a
conflict. The retry succeeds. The issue has the trace, a repro (6 of 30 runs on a one-minute CronJob) and latency
measurements. The PR logs a conflict at V(4) instead of through `HandleError`, with a unit test. Kubernetes was in code
freeze for v1.38 when it was opened, so expect it in v1.39 at the earliest. An earlier report of the same thing,
#121070, was closed by the stale bot without triage.

**To check:** `gh pr view 144785 -R kubernetes/kubernetes --comments` (review comments, `/ok-to-test`, CI, labels) and
`gh issue view 144783 -R kubernetes/kubernetes --comments`. Review feedback is Jake's to answer: amend the single commit
in `~/dev/kubernetes` (branch `cronjob-quiet-conflict`) and `git push --force-with-lease`, no fixup commits. If a
maintainer asks for option 2 or 3 from the issue instead, that's a rework of the PR, not a new one. Once it merges, find
the first release that has it (the PR's milestone, or `git tag --contains <merge commit>`). When the cluster runs that
Kubernetes version, confirm the controller-manager logs no longer show the conflict
(`kubectl -n kube-system logs <kube-controller-manager pod> --since=24h | grep -c "Operation cannot be fulfilled on cronjobs"`
should be 0), then remove the CronJob entry from the known-noise list in
[`../skills/upgrade-checker/instructions.md`](../skills/upgrade-checker/instructions.md) and delete this item. No target
date; this depends on upstream.
