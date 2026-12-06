# READY

Cluster-readiness backlog — each of these is its own effort, meant to be tackled separately rather than all at once.
This list is in roughly priority order.

## MacBook Pro host: finish the move to QEMU

The Mac Studio and the 2018 MacBook Pro (`jakerobb-mbp`, `.9`) are meant to run `talos-worker-*` the same way: a QEMU
LaunchDaemon, [host-deploy](../docs/host-deploy.md), the `talos-vm-kick` helper, and an unattended FileVault unlock. The
code for the MBP is written (see [`../docs/mbp-worker-qemu.md`](../docs/mbp-worker-qemu.md): a QEMU build with no Homebrew,
a launcher shared with the Studio, the daemon plist and the host-deploy manifest). What is left is doing it:

- **Cutover.** Follow the runbook in `mbp-worker-qemu.md`: install host-deploy and `talos-vm-kick` on the MBP, move
  the UTM disk to `~/talos-vm/disk.qcow2`, run `scripts/mbp-worker/install.sh`, test a plain reboot (kexec may hang under
  HVF on x86 as it did on the Studio), and uncordon.
- **Studio re-install.** The launcher moved to `scripts/talos-vm-host/run-vm.sh` and the Studio's plist now carries the
  VM settings, so host-deploy will raise NEEDS_INSTALL for both on the Studio. The generated QEMU arguments are
  byte-identical, but installing restarts the VM: drain `talos-worker-studio` first, then run
  `scripts/studio-worker/install.sh`.
- **FileVault unlock for the MBP.** Not possible remotely: the Mac has no network at the FileVault screen (tested
  2026-11-27). The watchdog on rpi5-1 alerts instead (`UNLOCK_MODE=alert`,
  [`../docs/unlock-watchdog.md`](../docs/unlock-watchdog.md)). Left in place in case pre-boot SSH on Intel is tried
  later.
- **Retire UTM** once the VM has run on QEMU for a while: delete the `disk.qcow2.utm-backup` clone and the UTM VM.

## Dual-stack cluster (IPv4 + IPv6)

The cluster is IPv4-only: pods (`10.244.0.0/16`), Services and the Cilium LB pool (`192.168.102.128/26`) have no
IPv6, and the nodes have no IPv6 addresses. That was fine until the in-cluster Unbound
([`../argocd/README.md`](../argocd/README.md#unbound-in-cluster-copy-deployed-2026-09-29)) needed an IPv6 address to
hand out. Its VIP is IPv4 only (`192.168.102.130`), so for now DHCPv6/RA on the Server and Trusted VLANs should keep
advertising only the jump box's `fd3d:b17d:9f8e:102::2` as an IPv6 resolver.

Dual-stack is a project of its own, not a side effect of Unbound: it touches every workload and needs a maintenance
window. Rough steps:

- Add an IPv6 pod CIDR and service CIDR (from the `fd3d:b17d:9f8e::/48` ULA space) to the control-plane config, and
  enable IPv6 in Cilium (`talos/cilium/values.yaml`). Cilium's pod CIDR allocation has to match the Talos
  `podSubnets`, same as for IPv4.
- Give every node a stable IPv6 address (SLAAC or a reservation), including the MBP's UTM VM.
- Add an IPv6 block to the `homelab-pool` LB pool, and set `ipFamilyPolicy: PreferDualStack` on the Gateway's and the
  Unbound Service, with a pinned IPv6 address for Unbound.
- **Check first:** whether Cilium's L2 announcements answer IPv6 neighbor discovery (NDP) on the version we run. If
  they don't, an IPv6 LB IP can't be announced on the LAN, and the alternatives (BGP, a different approach) change the
  plan.
- Check every workload that hard-codes an address family or a `0.0.0.0` bind, and the UniFi firewall rules between
  VLANs, which need IPv6 equivalents for anything the cluster serves.
- On the UniFi side, DHCPv6 only hands out DNS servers to clients that speak DHCPv6. SLAAC with RDNSS reaches more
  devices (Android in particular ignores DHCPv6), so switch the Server and Trusted VLANs to SLAAC when adding the
  Unbound IPv6 address, as some of the other dual-stack VLANs already are.

Then add the IPv6 VIP to the Server and Trusted VLANs' IPv6 DNS servers next to the jump box's.

## Secrets rotation (external systems)

The goal is peace of mind and following best practice, not a compliance regime. Nothing has ever been rotated, and
there's no inventory. The scope is deliberately narrow: credentials issued by an *external* system (a provider's API
token, a service account), because those are the ones that grant access beyond this cluster and that a leak would
make worst. Out of scope: Authelia's internal keys and OIDC client secrets, the SOPS age key, the Talos secrets
bundle, and the Zigbee and Z-Wave network keys. Rotating those is invasive (re-pairing devices, re-encrypting the
Authelia database, re-keying every SOPS file) for little gain at this scale.

Rotating one of these is mostly small: create a new credential at the provider, put it in the `homelab-k8s` vault (or
re-encrypt the SOPS file), force-sync and restart the consumer (see "Adding or rotating a secret" in
[`../argocd/README.md`](../argocd/README.md#adding-or-rotating-a-secret)), confirm it works, then revoke the old one.
The old credential should be revoked last, so nothing breaks in between.

Rough inventory, to be checked against the repo, 1Password and each provider before trusting it:

- **Docker Hub:** the read-only token in the `renovate` GitHub Environment (`renovate-on-publish`).
- **Cloudflare:** the cluster's API token (cert-manager and external-dns, from the `homelab-k8s` vault) and Terraform's
  separate token (`terraform/cloudflare/secrets/`).
- **TrueNAS:** API keys for democratic-csi (two drivers), and `truenas-exporter`. democratic-csi's key is
  already due for replacement with a least-privilege user; see [`FUTURE.md`](FUTURE.md#democratic-csi-on-truenass-json-rpc-api-hold-hexostruenas-below-26x),
  and rotate it as part of that.
- **UniFi:** Unpoller's login, and `UNIFI_TOKEN` in the Compose `.env`.
- **Proxmox:** Terraform's token (`terraform/proxmox/secrets/`).
- **Home Assistant:** the `claude-ops-token` long-lived access token on the non-admin `claude` user (created 2026-10-19,
  stored in the `home-assistant-claude` item in the `homelab-k8s` vault). It can read every entity and call services, so
  treat it like an admin-adjacent credential; Claude only reads state with it.
- **GitHub:** the Renovate token, and the self-hosted runner's registration.
- **Backblaze B2:** the Terraform state key, the etcd-backup key, the P3 Plus backup key, and the NAS Cloud Sync key (the
  `b2-nas-backups` item in the `homelab-k8s` vault, scoped to `jakerobb-homelab-nas-backups`). All four should already be scoped to
  one bucket each; confirm that, and that none is the master key.
- **Brevo:** the SMTP login in `scripts/secrets/msmtprc.sops.yaml`.
- **1Password:** the `homelab-external-secrets` service account token, which can be replaced as documented under
  [ESO bootstrap](../argocd/README.md#eso-bootstrap-one-time-manual). It's the least risky one to practice on.
- **Not in the repo:** account logins (Cloudflare, B2, GitHub, UniFi, HexOS/TrueNAS admin, Hover). Passwords and 2FA are
  1Password's job; just check each account for long-lived API tokens nobody remembers creating.

Suggested approach:

1. The Compose migration is finished (only Unbound, Telegraf, Vector and `nut-upsd` remain), so the list is as short as it will get; check whether `UNIFI_TOKEN` and the NUT passwords are still needed.
2. Write a runbook under `docs/` (and add it to `docs-site/mkdocs.yml`'s `nav:`): for each credential, which provider
   issued it, its scopes, where it's stored, and how to rotate it. Note any that are over-privileged and replace them
   with narrower or per-consumer credentials as you go, which is the bigger win than the rotation itself.
3. Do one rotation of everything as a dry run, noting where it hurt.
4. Set an expiry wherever the provider allows one, and otherwise a yearly calendar reminder to rotate. Rotate
   immediately if a credential might have leaked (pasted somewhere, a laptop lost).

## Security hardening (from the 2026-10-04 review)

A read-only review of the repo, the cluster and rpi5-1 found a solid baseline (Authelia default-deny with two-factor,
pinned image tags, key-only SSH, protected `main`) and the gaps below. Each is its own small effort. What the review
did *not* cover (UniFi's inter-VLAN firewall and any WAN port forwards, what Cloudflare exposes to the internet,
Proxmox and TrueNAS/HexOS API exposure, and 2FA on the GitHub, 1Password, Cloudflare and UniFi accounts) still needs a
separate look.

### Narrow the rpi5-1 firewall's NUT rule

The rpi5-1 host firewall has been enforcing since 2026-11-04 (see [`../docs/rpi5-1-firewall.md`](../docs/rpi5-1-firewall.md)).
Decide whether to narrow NUT (`:3493`) from the whole Server VLAN to the worker nodes, which is all that uses it. Jump-box OS
upgrade (Debian 12 to 13) is tracked in `FUTURE.md`.

### Pin container images by digest

`docker:pinDigests` is in `renovate.json` (2026-11-09; see `argocd/README.md`, "Image digest pinning"), alongside the existing
GitHub Actions pinning. A local Renovate dry run found 50 images to pin. What's left:

- Review and merge the grouped "container image digest pins" PR when Renovate opens it, then watch ArgoCD sync every app (the
  image is the same, but each pod is replaced). Then move this section to [`DONE.md`](DONE.md).
- Pin the `tag:` values in the Authelia and democratic-csi Helm values, which are deliberately excluded for now. Check with
  `helm template` that each chart renders `tag: vX@sha256:...` into a valid image reference, then widen those regex managers to
  capture `currentDigest` and drop the exclusion rule in `renovate.json`.
- Decide whether digest-only updates for any images should auto-merge (today they don't; a same-tag rebuild is a manual PR).

### Gate the jump-box Terraform jobs with an Environment

Deferred 2026-10-04. The Terraform plan and apply jobs run on rpi5-1, which holds Terraform's SOPS age key, for any PR
from a branch in this repo. Renovate's token now has the Workflows permission, so a stolen token could push a branch
that changes a workflow and runs on that runner. Putting those jobs behind a GitHub Environment with you as a required
reviewer closes that, at the cost of approving each Terraform PR (including Renovate's provider bumps) before it runs.
Revisit if the token's scope widens, a second person gets write access, or the jump box gains more access.

## Go apps: loose ends from the 2026-10-09 CI and Renovate work

The four Go apps (`restock-radar`, `nut-relay`, `truenas-exporter`, `modbus-eth-controller`) now share the same `ci.yml`
and `docker-publish.yml`, have required PR checks and signed commits, and are covered by this repo's Renovate CronJob
(see [`DONE.md`](DONE.md#go-apps-shared-ci-required-checks-and-renovate-coverage)). Each item below is small and
independent.

### Prove modbus's signed Swagger commit

The publish workflow regenerates Swagger docs and commits them back to `main` with the `jakerobb-apps-bot` GitHub App's
token, through the GraphQL `createCommitOnBranch` call, so GitHub signs it. The app bypasses `main pr` and not
`main integrity`. Every publish so far found no docs changes, so that path has never actually pushed. Next time a PR
changes the API annotations, check the publish run after merge: "Commit and push changes" should succeed, and a new
`chore: auto-update swagger docs` commit should appear on `main` as verified, authored by the app. If it's rejected, the
error names the rule that blocked it.

### Make the four repos' rulesets agree

They drifted while being set up. restock-radar, nut-relay and truenas-exporter each have one `main` ruleset (deletion,
force-push, signatures, PR and checks, no bypass). modbus has two: `main integrity` (no bypass) and `main pr` (the app
can bypass). "Require branches to be up to date" is on for nut-relay and truenas-exporter and off for restock-radar and
modbus. restock-radar also requires `ui`, which the others don't have. Pick the settings you want, apply them everywhere
and write them down. Only modbus needs the split form, because it's the only one with a bot that pushes to `main`.

### A read-only Docker Hub token for CI

CI's `docker` job logs in with the same `DOCKERHUB_TOKEN` that publishes images, and any branch in these repos can read
it during a CI run. Create a second, read-only (public repositories) token, store it as a separate secret, and use that
one in `ci.yml`. Leave the write token to `docker-publish.yml`.

### Let Renovate read vulnerability alerts

Renovate logs "Cannot access vulnerability alerts" for homelab and restock-radar. Add **Dependabot alerts: Read-only**
to its token, so security-driven updates can be flagged as such. Optional.

### Stop copying the workflows

`ci.yml` and `docker-publish.yml` are now copies in four repos, kept in sync by hand, and the last round showed how easily
they drift. A reusable workflow in one repo (called with the image name and whether there's a UI) would turn the
next change into one PR. The catch is that every repo then depends on one repo, and modbus's Swagger step is a special
case. Worth it if a fifth Go app turns up, or the next shared change is as big as this one was.

### Smoke-test restock-radar in a temporary namespace

Nothing checks that a restock-radar image starts before it ships: CI builds it, `docker-publish.yml` pushes it, and
Renovate's auto-merge deploys it, with only the readiness probe and `progressDeadlineSeconds` to catch a bad one (and
restock-radar uses `Recreate`, so there's no old pod to fall back on). Add a CI check that deploys the freshly built image
into a temporary namespace on the cluster, waits for it to be Ready, runs a few smoke tests against it (`/health`, a page
load, one API call), and deletes the namespace. Questions to settle first: where it runs (the ARC runners have no
Kubernetes API access and no LAN route by design, so it needs its own runner or a different approach, such as `kind` on a
GitHub-hosted runner), how to give it a throwaway config and volume rather than the iSCSI one, and whether it gates the
publish (so a failing image is never pushed) or the deploy. Then consider the same for the other three apps.

## VolumeSnapshots for the iSCSI volumes

Nothing here can take a VolumeSnapshot today. The external-snapshotter CRDs are installed
([`../manifests/external-snapshotter/`](../manifests/external-snapshotter)) but not the snapshot-controller or its
validating webhook (`../argocd/README.md`, "external-snapshotter CRDs"), there's no `VolumeSnapshotClass`, and
democratic-csi has `volumeSnapshotClasses: []` in
[`../argocd/apps/democratic-csi/application.yaml`](../argocd/apps/democratic-csi/application.yaml). Turning them on
means installing the controller, defining a class for the driver (which makes ZFS snapshots on HexOS through the
TrueNAS API), proving a snapshot and a restore on a throwaway PVC, and adding something to take them on a schedule
and prune them. That touches the storage path every PVC shares, so it's a project of its own. Services that need a
backup today do it themselves onto `hexos-nfs` (Home Assistant, Scrypted and restock-radar all do), which keeps
working whatever happens to snapshots. Worth doing if a service turns up that can't copy its own data, or for
Prometheus and ClickHouse, whose volumes are too big to copy.

## Move the remaining hand-applied CRDs under ArgoCD

kube-prometheus-stack's CRDs have been ArgoCD-managed since 2026-10-02, using `ServerSideApply=true` plus the
`argocd.argoproj.io/compare-options: ServerSideDiff=true` annotation on the Application (no `Replace`). See the
`crds.enabled` bullet in [`argocd/README.md`](../argocd/README.md) for why both settings matter and the retest that proved
it. Three CRD sets are still applied by hand and drift on every chart bump (the Prometheus ones had fallen a patch
release behind before the move):

- **External Secrets Operator** (`clustersecretstores`/`secretstores` are ~724KB as rendered; chart CRDs are installed
  with `installCRDs: false`, see `argocd/apps/external-secrets/application.yaml`).
- **external-snapshotter** (the "external-snapshotter CRDs" section of `argocd/README.md`).
- **SigNoz's clickhouse-operator** (3 CRDs shipped in the chart's `crds/`, see the SigNoz section of `argocd/README.md`).

The same recipe should work for each, but it's untested on these charts. For each one: render the chart's CRDs and run
`kubectl diff --server-side --force-conflicts` against the cluster first (the dry run is what showed the Prometheus
version drift), then flip the chart to ship CRDs (or add a small Application for the raw manifests), add the SSA and
ServerSideDiff settings, and confirm `argocd-controller/Apply` shows up in the live CRDs' managed fields. Weigh the
prune risk before enabling: with `prune: true`, removing a CRD from the source deletes every custom resource of that
kind. Adding `argocd.argoproj.io/sync-options: Prune=false` to each CRD, where the chart lets you, is the safeguard.
When a set moves, delete its manual-apply section from the README in the same PR.

## Watch the first Renovate auto-merges, then widen the rules

The tier-1 `AUTO-MERGE` rules in [`../renovate.json`](../renovate.json) (our own app images, GitHub Actions patch/digest, the
`renovate/renovate` image, patch bumps of Glance/Headlamp/Radar) are merged by the CronJob's 11:30am, 12:30pm and 1:30pm weekday runs
([`../manifests/renovate/cronjob.yaml`](../manifests/renovate/cronjob.yaml)).

Checked 2026-11-09: the schedule works. PRs 559 to 562 (our own images) were opened by the 11:30am run on Fri 2026-11-06 and merged at
12:31, 12:32, 1:31 and 1:32pm, two per run, and nothing has merged outside the window. The weekend ones (573, 574, 582) are
correctly still open. What's left:

- **Lint flakes block auto-merge.** PR 582 (and 577) failed `lint` on 2026-11-08 because `helm template` got `504 Gateway Time-out`
  from GitHub release downloads for six charts. A red `lint` means Renovate won't merge, and nothing retries. Re-run the job when it
  happens; better, make lint retry chart fetches (or cache them).
- Confirm the weekday of 2026-11-09 merged 573 and 574 (the first full weekday with a backlog), and that nothing fires
  `ArgoApp*` or `PodCantStart` after an own-image merge. No such alert fired in the 14 days to 2026-11-09.
- `internalChecksFilter: strict` isn't hiding updates that should be open (a package without a release timestamp and a
  `minimumReleaseAge` is held back; check the Dependency Dashboard).

Then consider widening, one slice at a time, with the reasoning in [`../argocd/README.md`](../argocd/README.md#renovate-dependency-updates-decided-and-deployed-2026-09-16):
Helm charts without CRDs, patch bumps of other apps, and charts with CRDs only after the remaining hand-applied CRDs are
under ArgoCD (the item above) and the rendered diff covers them. Server-side dry-run in CI would be the extra gate for the
riskier slices. The runner image and tool pins need a check that tests the new runner, not the old one.

## Watch the new rollout deadlines

The readiness probes, the cluster-wide 180s deadline policy and the tightened startup budgets are all live (see
[`DONE.md`](DONE.md)). What's left is watching them on real rollouts:

- Watch for an unexpected `ArgoAppDegraded` on a slow rollout: the cluster default is 180s, and an app that legitimately needs
  longer wants an explicit value (startup budget + 2 minutes) or the annotation (see `docs/adding-an-app.md`).
- Home Assistant's recorder migration is checked: the 2026.11.0 upgrade stayed Ready with 0 restarts (2026-11-09), so its startup
  budget is enough. The same check is still open for InfluxDB after an unclean stop, which would replay its WAL, and for
  zigbee2mqtt if its coordinator handshake runs long.
- One slow rollout is unexplained: on 2026-11-04, `signoz-k8s-infra`'s `ArgoAppProgressingTooLong` fired from 15:13 to 17:18 UTC,
  with `KubeDaemonSetRolloutStuck` for its otel-agent over the same span. A DaemonSet stuck for two hours points at one node (the
  MBP or the Mac Studio worker?). Find which pod was stuck, via SigNoz logs for that window, and why.
- Still without a readiness probe, by choice or because the chart has no setting: see the "Not done" list in
  [`../argocd/README.md`](../argocd/README.md#readiness-probes-and-a-cluster-wide-progress-deadline-added-2026-10-18).

## Resilience follow-ups from the 2026-10-18 audit

Found while checking what the alerts and the cluster's history show. The alerts bundle that came out of it is in
[`DONE.md`](DONE.md); these are what's left.

- **ntfy delivery isn't verified.** The Healthchecks heartbeat covers Prometheus and Alertmanager but skips ntfy-alertmanager and
  ntfy. A small CronJob could publish a message, poll to confirm ntfy stored it, and ping a second Healthchecks check.
- **Optional: a B2-side freshness check.** The Cloud Sync failure alert is live (see [`DONE.md`](DONE.md)); it can't notice a sync
  that succeeds but copies nothing new. A check that the newest object in the bucket is under 36 hours old would.

## ArgoCD automated sync for its own chart

**Unblocked (2026-12-02):** the wait was for a few ArgoCD upgrades going cleanly through the manual sync (adopted
2026-10-18; see "Upgrading ArgoCD itself" in [`../argocd/README.md`](../argocd/README.md#upgrading-argocd-itself)). Many
argo-cd chart bumps have merged since (10.11.x to 10.20.2), and Argo is Synced and Healthy on v3.6.3; confirm that none
of those syncs went badly. Then consider `syncPolicy.automated` on
[`../argocd/apps/argocd/application.yaml`](../argocd/apps/argocd/application.yaml) so a merged Renovate bump is the whole
deploy. The case for it is a smaller blast radius than Cilium's (a broken Argo stops deploys, it doesn't take the network
down); the case against is that auto-sync keeps re-applying a bad version to a controller that can't revert it. Cilium
stays manual either way. Also rehearse the `helm install` recovery path first (noted in the README as untested since
adoption).

## Linode workload migration
**Unblocked (2026-12-02):** the Mac Studio worker is in the cluster, and what's left in Compose on rpi5-1 stays there by
design. (This was waiting on the Studio being online and all home workloads being moved.)

I have a Kubernetes cluster running in Linode (LKE). It runs my personal website and some apps I built. It's massive
overkill and costs way too much money. When all of the home workloads have been moved and the Mac Studio is online, 
there will be enough resources in-house to move almost all of that off the cloud. My intention is to serve the static 
content from their smallest static instance (used to be called a Nanode, $5/month) and serve APIs from the house. This 
is not normally something I'd recommend, but I have like four users and no uptime guarantees, so I feel good about it.
That $85/month saved will go a long way toward paying for the Mac Studio!

Also, this setup is constantly emailing me about high CPU usage and container restarts. I have not had time to 
investigate, but my plan is to eliminate most of it anyway. Every time I check the website itself, it seems fine.

## Memory requests for SigNoz's ClickHouse operator

**Unblocked (2026-12-02):** since signoz chart 1.0.0 the operator comes from Altinity's `altinity-clickhouse-operator`
subchart, which has `operator.resources` and `metrics.resources`. Both containers of `signoz-clickhouse-operator` still
run with none (about 30Mi used together). Set requests under `altinity-clickhouse-operator` in
[`../argocd/apps/signoz/application.yaml`](../argocd/apps/signoz/application.yaml), from real usage.

## Replace SigNoz's ZooKeeper with ClickHouse Keeper

ClickHouse's replicated tables keep their coordination state in ZooKeeper (`signoz-zookeeper-0`: a JVM using ~440Mi,
on an 8Gi `hexos-iscsi` PVC). Since chart 1.0.0 the chart's default is ClickHouse Keeper, which ships with ClickHouse,
is lighter, and is what upstream now tests against. We kept ZooKeeper for the 1.0 upgrade on purpose
([`../argocd/README.md`](../argocd/README.md#upgrading-to-chart-100), "ZooKeeper is kept on purpose"), and the
values still say `keeper.enabled: false` / `zookeeper.enabled: true`.

Don't just flip those two values. ClickHouse would start on an empty coordination store and the replicated tables
would go read-only, the same failure as the 2026-11-21 log-ingestion stall (see [`DONE.md`](DONE.md)), but on every
table. Follow the upgrade guide's "Migrate ZooKeeper to ClickHouse Keeper" procedure
([guide](https://signoz.io/docs/operate/migration/upgrade-0-152/)), which carries the existing state over. Rough
steps:

- **Snapshot first.** `ssh truenas-ops` and `sudo zfs snapshot <zvol>@pre-keeper` for the ClickHouse and ZooKeeper
  zvols (`zfs list -t volume | grep <pvc-id>`). Those snapshots are the rollback.
- **Migrate and switch** in a quiet window, per the guide. Then set `keeper.enabled: true` and
  `zookeeper.enabled: false` in [`../argocd/apps/signoz/application.yaml`](../argocd/apps/signoz/application.yaml),
  giving Keeper `persistence.storageClass: hexos-iscsi`, requests/limits, and the Radar annotation if it needs one.
- **Verify.** `kubectl -n signoz get chi` is `Completed`, and its `spec.configuration.zookeeper` points at Keeper.
  `system.replicas` has no `is_readonly = 1` rows. New logs arrive, and the "SigNoz logs stale" alert stays quiet.
- **Clean up.** Delete the old `data-signoz-zookeeper-0` PVC once Keeper has run for a while. Then update the
  ZooKeeper comments in `application.yaml` and the SigNoz section of `argocd/README.md` (the "ZooKeeper is kept on
  purpose" note and the resource table).

## Decide whether to fork go-sdk and the 1Password SDK

**Due since 2026-12-01.** Neither upstream has moved since our 2026-10-07 replies:
[extism/go-sdk#102](https://github.com/extism/go-sdk/issues/102),
[onepassword-sdk-go#288](https://github.com/1Password/onepassword-sdk-go/issues/288) and
[external-secrets#6941](https://github.com/external-secrets/external-secrets/issues/6941) are all open. Weigh forking
against `manifests/eso-restarter/` covering it: no wedge since the current ESO pod started on 2026-11-25. Background is in
[`FUTURE.md`](FUTURE.md) ("Follow up on the 1Password SDK stack-leak reports").
