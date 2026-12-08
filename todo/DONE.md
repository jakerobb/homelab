# DONE

Completed cluster-readiness work, kept for reference — what was decided, why, and where the resulting configuration
lives. Roughly grouped by topic rather than strict chronological order.

## MS-A2 to 64 GB, Studio worker, iGPU buffer (2026-12-04)

**Done.** The runbook is [`../docs/studio-worker-and-ram-upgrade.md`](../docs/studio-worker-and-ram-upgrade.md); all
three phases are complete. `talos-worker-studio` joined on 2026-11-06. On 2026-12-04 the MS-A2 went from 32 GB to 64 GB
(two passes of memtest86+, about 4 hours, no errors), Proxmox VE 9.2 to 9.3.1 (kernel 7.0.14-32), and TrueNAS 25.10.7
to 25.10.8. HexOS now has 32 GiB and `talos-worker-1` 24 GiB, the same as `talos-worker-mbp`, leaving about 5.5 GiB for
the host. The BIOS's UMA Frame buffer Size went from 2G to 1G (Advanced, AMD CBS, NBIO Common Options, GFX
Configuration), and `free -m` on the host went from 61,977 MB to 62,985 MB. The iGPU stays enabled for the HDMI
console. restock-radar and ntfy kept running through the outage on their stand-ins (`scripts/nas-outage/nas-outage.sh`),
with hand-overs of 5 and 11 seconds.

## SigNoz log ingestion stalled twice, now alerted (2026-11-22)

**Done.** Log ingestion stopped for about 8 hours on 2026-11-21 and again on 2026-11-22, unnoticed both times. First,
`signoz_logs.tag_attributes_v2` came up read-only after a ClickHouse restart (error 231: its local parts didn't match
ZooKeeper's), so every collector insert into it timed out at 14 s and the batches were dropped. Fixed by touching
`/var/lib/clickhouse/flags/force_restore_data` and deleting the ClickHouse pod, which moved the unexpected parts to `detached`.
Then ClickHouse restarted again and the collector, up 41 hours, never recovered (`couldn't PrepareBatch ... context deadline
exceeded`) until `kubectl -n signoz rollout restart deploy signoz-otel-collector`. The logs from those gaps are gone. Why the
table and ZooKeeper diverged is unknown. The "SigNoz logs stale" rule in
[`../terraform/signoz/alert-stale-logs.tf`](../terraform/signoz/alert-stale-logs.tf) now fires after 10 minutes with no
in-cluster logs; its header says what to check.

## kubeconform external-secrets.io schema pin dropped (2026-11-12)

**Done.** The pin to catalog commit `f3e4382` is gone from [`../.github/workflows/lint.yml`](../.github/workflows/lint.yml). The
catalog's `main` loads the `ClusterSecretStore` schema again, even though datreeio/CRDs-catalog#991 and #964 were still open. A full
local render (218 files, 706 resources) validates with 0 errors, 17 files of which use `external-secrets.io`. The Cilium pin beside it
stays.

## SigNoz ClickHouse volume plateaued (2026-11-11)

**Done (no change needed).** `data-volumeclaim-template-chi-signoz-clickhouse-cluster-0-0-0` is at 21G of 30G (71%) on 2026-11-11,
down from 22G (74%) on 2026-11-04, so the 30-day TTL window has finished filling and the volume is flat. No resize or retention
change needed.

## kube-prometheus-stack v93 lint unblocked (2026-11-11)

**Done.** [prometheus-operator#8953](https://github.com/prometheus-operator/prometheus-operator/issues/8953) was closed on 2026-11-10 with
v0.95.2, and Renovate's kube-prometheus-stack v93 PR ([#577](https://github.com/jakerobb/homelab/pull/577)) merged at 2026-11-10 21:24Z.
The cluster runs `prometheus-operator:v0.95.2` and `prometheus-config-reloader:v0.95.2`.

## Alert when the NAS's Cloud Sync fails (2026-11-09)

**Done.** The `NAS app backups to B2` task's post-script pings a Healthchecks.io check (period 1 day, grace 4 hours). TrueNAS runs a
Cloud Sync post-script only after rclone exits 0, so the ping means the last run succeeded, and a failed run or a run that never
happened both stop it and trigger an email. The check reports "up" after a manual run. Setup and the alarm test are in
[`../docs/nas-offsite-backup.md`](../docs/nas-offsite-backup.md#failure-alert-healthchecksio). Not covered: a sync that succeeds but
copies nothing new (see the optional B2-side check in [`READY.md`](READY.md)).

## Home Assistant backup shrink explained (2026-11-09)

**Done (no change needed).** `ha-config-*.tar.gz` fell from about 20MB to 1.3MB on 2026-11-06. Comparing the 11-05 and 11-06 archives,
the difference is HACS: `custom_components/hacs/` (its frontend bundle and source maps are most of the size) and `.storage/hacs.*`
(including a 3.7MB `hacs.repositories`) are in 11-05 and gone in 11-06, replaced by `.storage/marketplace.*` files. The
backup CronJob didn't change (its manifest was last touched 2026-10-29). The cause is the HA 2026.11.0 upgrade: HACS became
a built-in "Marketplace" in that release ([release notes](https://www.home-assistant.io/blog/2026/11/04/release-202611/)). On the
pod's first start on 2026-11-05 14:54:08 it wrote `.storage/marketplace.*`, and the `custom_components/hacs` directory's mtime
changed a second later, i.e. HA migrated and removed the old integration itself. Custom components installed through HACS
(`ac_infinity`) are still there, and the entity registry and other `.storage` files are in every archive. Leftovers: an old
`.storage/hacs.critical` (harmless), and anything that referenced the `hacs` integration, such as a template using
`integration_entities('hacs')`, now has to use `marketplace`.

## NAS app backups copied offsite to B2 (2026-11-09)

**Done.** The Home Assistant, Scrypted, change-detection and restock-radar backups on `data/k8s-nfs` now go to a private B2 bucket
(`jakerobb-homelab-nas-backups`) from a daily TrueNAS Cloud Sync task, with a 30-day lifecycle rule so a bad sync can be undone.
The first run copied 72 files (843.8 MiB) and a restored Home Assistant tarball matched its source. Two things differed from the
plan: TrueNAS 25.10.7's rclone (v1.70.2) authorizes against B2's v1 API, which Backblaze rejects for these keys with
`400 ... not supported on API version number 1`, so the credential is an S3 one on B2's S3 endpoint; and the bucket-scoped key needs
`listAllBucketNames` as well as `listBuckets`, or the S3 `ListBuckets` call returns `403 not entitled`. Details and the restore proof
are in [`../docs/nas-offsite-backup.md`](../docs/nas-offsite-backup.md).

## `zigbee2mqtt-data` growth explained (2026-11-09)

**Done (no change needed).** The 2026-10-18 audit projected the 1Gi volume full in about 45 days. It uses 182MB of 973MB, and nearly
all of that is `log/`: Zigbee2MQTT starts a new log directory (up to about 26MB) at each restart and keeps 10, so it levels off near
260MB and the oldest directory has already been pruned. The straight-line projection was wrong. To make it quieter, lower
`advanced.log_level` or `log_directories_to_keep`.

## ClickHouse memory and `metric_log` TTL fixes confirmed (2026-11-09)

**Done (confirmed and cleaned up 2026-11-09).** The 2026-11-08 changes (ClickHouse limit 8Gi to 12Gi, `metric_log` TTL 30 to 14 days
with `ttl_only_drop_parts = 1`; #584, #585) held through the 00:00 UTC rollover: no failed `MergeParts` in any hour from 11-08
through 11-09 12:00 UTC, every `TTLDropMerge` that day succeeded (including the old `metric_log_0`, the live test of the 12Gi cap),
and `signoz-alert-relay` showed no `[No data] Packet loss` after 11-08 11:45 UTC. The renamed leftovers `system.metric_log_0`
(979 MiB) and `system.metric_log_1` (1.9 MiB) were dropped by hand; ClickHouse never drops renamed system tables itself.

## Mac Studio on the Temperatures dashboard (2026-11-08)

**Done in the repo; the Terraform still needs applying.** The Studio was already shipping metrics (installed 2026-11-06, scraped as
`192.168.102.22:9273`). Its temperatures and fans come from macmon, not `powermetrics`' SMC sampler, which Apple Silicon doesn't have
(see [`../docs/mac-host-metrics.md`](../docs/mac-host-metrics.md)). So the dashboard needed new queries after all:
[`../terraform/signoz/dashboard-temperatures.tf`](../terraform/signoz/dashboard-temperatures.tf) now plots
`macmon_temperature_cpu_avg` and `macmon_temperature_gpu_avg` in the CPU and GPU panels (die averages, about 28 °C at idle) and
`macmon_fan_rpm` in the fan panel (one line per fan). The speed-limit panel stays Intel-only: the Studio has no
`thermal_cpu_speed_limit_percent`.

## Re-audit memory requests (2026-11-04)

**Done in the repo; the Talos patch still needs applying.** Re-ran the 14-day p95/max comparison once the post-2026-09-24
history had accrued. The expected 2-3GiB of over-requesting had mostly gone: the kube-apiserver now runs *above* its 1536Mi
request (p95 1.6-1.8Gi, max ~2.1Gi), so it was raised to 2048Mi, and kube-controller-manager went 192Mi to 256Mi (p95 hit
192Mi on one node). cilium-agent (448Mi) and otel-agent (384Mi) are one chart value for every node and the busiest nodes
(worker-mbp for Cilium; worker-1 and mbp for otel-agent) sit right at it, so they stay. cilium-envoy peaks at ~107Mi against
128Mi. The remaining over-requests (signoz, argocd-repo-server, democratic-csi, ntfy) total under 1GiB and were left alone:
nothing is short of schedulable memory, so the saving isn't worth the eviction risk.

## HexOS iSCSI target out of command memory: retired

**Done (2026-11-04).** The Prometheus and SigNoz ClickHouse volume stalls of 2026-09-29 to 10-13 were SCST (the iSCSI target on the
HexOS VM) failing to allocate 8 MiB command buffers (`Allocation of sgv_pool_obj failed (size 8388608)` in `/var/log/scst.log`),
answered BUSY/QUEUE FULL until the worker's write timed out after 180s. Two changes fixed it: the VM went from 8GB to 10GB RAM
(2026-10-08, [`../terraform/proxmox/hexos.tf`](../terraform/proxmox/hexos.tf)) and the initiators' `max_sectors_kb` was capped at 1024
on all four workers ([`../talos/patches/iscsi-max-sectors.yaml`](../talos/patches/iscsi-max-sectors.yaml); the mbp 2026-10-12, the
rest 2026-10-16). The target advertises an 8 MiB optimal transfer length, which is why every disk sat at 8192 before; the session's
`MaxBurstLength` is only 1 MiB.

Evidence for retiring: the last burst was 2026-10-13 (about 13,000 failures that day), with 53 more on 10-15. Since the cap reached
all workers, the only failures were 19 on 2026-10-29 14:01 EDT, during the workers' shutdown (SCST logging `NEXUS_LOSS_SESS` as the
sessions dropped), with no stall and no `detected conn error`, `timing out command` or ext4 errors on any worker. Nothing in the
last 24 hours either. The `ISCSIVolumeWritesStopped` and `ContainerOOMKilledRepeatedly` alerts in
`argocd/apps/kube-prometheus-stack/application.yaml` stay as the tripwire, replacing the daily check. If it returns, the fallback is
raising `scst_max_cmd_mem` / `scst_max_dev_cmd_mem` (2486 and 994 MB at 10GB of RAM, scaled to 25% of RAM; read-only module
parameters, so a modprobe option plus a reload or NAS reboot, which a TrueNAS update may undo). Since 2026-12-04
HexOS has 32 GiB, so the limits are 8024 and 3209 MB, more than three times what they were when this was fixed. The unexplained 94-second outage of
all four workers on 2026-10-08 17:15 EDT was never explained and has not recurred.

## rpi5-1 host firewall: enforcing

**Done (2026-11-04).** After the 2026-11-01 rule update ([`../docs/rpi5-1-firewall.md`](../docs/rpi5-1-firewall.md)), three days of
log-only output showed only broadcast UDP (UniFi discovery on 10001, TP-Link/Kasa on 9999 and 20002/20004, NetBIOS 138, SSDP, DHCP), which a
reject can't answer anyway. No unicast hits, and Proxmox's nightly backups were clean. `sudo ./install.sh enforce` was run on rpi5-1;
SSH, the API, all nodes and `nut-exporter` were fine afterward.

## Doorbell relay PoE auto-recovery stays off

**Done (confirmed 2026-11-01).** UniFi's "device auto-recovery" on USW Pro HD 24 PoE Port 18 (the modbus eth relay) was turned
off by hand on 2026-10-22 after it re-enabled itself once. A week later SigNoz had no "power-cycled Port 18" log lines in the
previous 24 hours (before, it cycled about every 35 minutes), so the setting held. If the cycling returns, suspect a UniFi Network
update or a re-adoption of the switch.

## Radar no longer flags completed CronJob pods

**Done (2026-10-25 upstream, confirmed 2026-10-28).** Radar's Issues page used to show every finished Job/CronJob pod as a
"Controller reports a problem" warning ([skyhook-io/radar#2302](https://github.com/skyhook-io/radar/issues/2302)). The fix
(skyhook-io/radar#2303, "Keep successfully completed Pods out of condition-based Issues") shipped in chart 1.18.2, which
`argocd/apps/radar/application.yaml` now pins. Radar shows no such warnings.

## Headlamp's ServiceAccount narrowed to `view`

**Done (2026-10-21), verified 2026-10-22.** The `headlamp` ClusterRoleBinding
([`../manifests/headlamp/clusterrolebinding.yaml`](../manifests/headlamp/clusterrolebinding.yaml)) now binds Headlamp's own
ServiceAccount to the built-in `view` role instead of `cluster-admin`, so a compromised Headlamp pod no longer owns the cluster.
Once logged in through OIDC, Headlamp sends the user's own token to kube-apiserver, and the `oidc-admin` binding authorizes it.
Verified by scaling the Browserless deployment from Headlamp: the write succeeded (ArgoCD's self-heal reverted it a second later),
and `kubectl auth can-i update deployments/scale` answers no for the ServiceAccount and yes for `jakerobb@gmail.com`. If a Headlamp
feature ever breaks, it's using the ServiceAccount's token; give it a small custom role rather than restoring `cluster-admin`.

## SSH hardening on rpi5-1 and free GitHub security features

**Done (2026-10-21).** From the 2026-10-04 review. `/etc/ssh/sshd_config.d/10-hardening.conf` on rpi5-1 sets
`PermitRootLogin no` and `X11Forwarding no` (key-only auth was already on). CodeQL's default setup, scanning the `actions`
language, is on for homelab, restock-radar, nut-relay, truenas-exporter and modbus-eth-controller. Homelab has a
[`SECURITY.md`](../SECURITY.md) and private vulnerability reporting. The `$GITHUB_OUTPUT` quoting fix went into all four Go
apps' `docker-publish.yml`, and 29 merged remote branches were deleted from restock-radar, truenas-exporter and
modbus-eth-controller (kept: restock-radar's `hardening`, which has two commits no merged PR matches, and modbus's
Renovate branch with an open PR). "Automatically delete head branches" was already on in every repo.

Dependabot malware alerts were turned on by hand in all five repos (no API field for it), along with secret scanning on
nut-relay and push protection on nut-relay and restock-radar (2026-10-22).

## Hardware migration (SSD install, Proxmox, Talos worker, HexOS VM)

**Done (2026-09-18).** Originally a phased checklist in README.md (B2 backup, physical SSD install, Proxmox, Talos
worker join, HexOS VM); merged in here once complete. B2-backed up the 4TB P3 Plus, physically installed it and the 2TB
T500 into the MS-A2, installed Proxmox VE 9.2-1 to the original 1TB boot SSD (runbook: [
`../docs/proxmox-install.md`](../docs/proxmox-install.md)), joined two Talos worker VMs to the existing Pi control plane
via Terraform (`terraform/proxmox/talos-worker.tf`) — pivoting from BGP to Cilium L2 announcements along the way after
an unresolved UCG Fiber routing bug (see
"Ingress" below) — then built the HexOS VM with both new NVMes passed through via PCIe and a ~4TB pool (P3 Plus, with
the T500 ending up as a dedicated ZFS log device rather than striped capacity) with NFS/SMB shares (runbook:
[`../docs/hexos-install.md`](../docs/hexos-install.md)). Two loose ends from that checklist were tracked separately
rather than as part of this entry:
restoring the P3 Plus data from B2 (done, 2026-09-20) and the mail-alerting queue gap found along the way (done, 2026-09-25; see below).

## Cilium `upgradeCompatibility` flag removed

**Done (2026-10-16), synced 2026-10-17.** The `upgradeCompatibility: "1.19"` key,
set as a one-time flag during the 1.19→1.20 upgrade (2026-09-15), was removed from
[`../talos/cilium/values.yaml`](../talos/cilium/values.yaml) after Cilium 1.20.2 ran from 2026-09-16 with zero restarts on any
agent, envoy or operator pod (checked 2026-10-15). Its one effect was keeping `envoy-xds-mode` unset (the agent's legacy-safe
default) instead of 1.20+'s `"ads"`. The manual sync was done the evening of 2026-10-17 (about 22:40 local, after the
`ArgoManualAppOutOfSync` alert fired as its first live test). `cilium-config` now has `envoy-xds-mode: ads`, all 7 agents and 7
envoys were recreated and are Ready, and over the next two hours none restarted and neither the agents nor the envoys logged
an error or an xDS NACK. Not checked: L7/Ingress traffic by hand. Background:
[`../talos/README.md`](../talos/README.md#cilium-version-management).

## ArgoCD manages its own Helm chart

**Done (2026-10-18).** ArgoCD's chart was the one recurring hand-run `helm upgrade`, so a merged Renovate bump only edited a
README code block and nothing deployed it. It's now an Application,
[`../argocd/apps/argocd/application.yaml`](../argocd/apps/argocd/application.yaml), reading
[`../argocd/install/values.yaml`](../argocd/install/values.yaml) through a `$values` ref, with **manual sync** like
Cilium (a bad version can break the controller that applies it). Before the first sync, `argocd app diff` and a server-side
diff of the rendered chart against the live resources showed only Argo's tracking annotation on each resource plus
`Prune=false` on the three CRDs (the chart already sets `ServerSideApply` on them; the `applicationsets` CRD is ~377KB), so no
`ignoreDifferences` was needed. The sync restarted nothing and the app stayed Synced on a hard refresh; the ten stale
`sh.helm.release.v1.argocd.*` Secrets were then deleted (never `helm uninstall`). Renovate now tracks `targetRevision` through
its built-in Argo manager, and the custom manager that watched the README was removed. Same day, the `argocd` CLI (v3.5.5, to
match the server) was installed on rpi5-1. Details: [`../argocd/README.md`](../argocd/README.md#upgrading-argocd-itself).
Automated sync is parked in [`FUTURE.md`](FUTURE.md).

## Renovate auto-merge, tier 1

**Done (2026-10-18).** A narrow slice of Renovate's PRs now merges itself once `lint` passes; everything else stays manual.
The rules are the `AUTO-MERGE` entries in [`../renovate.json`](../renovate.json): our own app images
(`docker.io/jakerobb/*`), GitHub Actions patch and digest bumps (held 3 days), the `renovate/renovate` image's minor and
patch (held 3 days), and patch bumps of Glance, Headlamp and Radar. Helm charts, CRD-bearing apps, Cilium, ArgoCD, ntfy, the
runner image and tool pins, Terraform and every major are excluded on purpose (reasons in
[`../argocd/README.md`](../argocd/README.md#renovate-dependency-updates-decided-and-deployed-2026-09-16)). Native GitHub
auto-merge can't follow a schedule, so Renovate merges itself (`platformAutomerge: false`) inside an `automergeSchedule` of
after 11am and before 1pm on weekdays, and the CronJob runs twice a day (4:30am opens PRs, 11:30am merges them) so a bad
deploy happens on a weekday at midday, with the owner at their desk and the house quiet. It was built after the safety net it relies on: the image-architecture and rendered-diff checks in `lint`,
the deploy alerts, and ArgoCD notifications to ntfy. Widening it is tracked in [`READY.md`](READY.md).

## Rollout guards on the auto-merged apps

**Done (2026-10-18).** Before Renovate started merging our own images unattended, the four apps got rollout guards in their
Deployments. `nut-exporter` and `truenas-exporter` had no readiness probe, so a new pod counted as Ready the moment its
container started; both now probe the same `/health` as their liveness probes (which deliberately doesn't depend on the UPSes or
TrueNAS). `restock-radar` and `modbus-controller` already had one, and use `Recreate` on purpose (one SQLite file; never two
controllers on the relay board), so for them there is no old pod to fall back on. All four now set `progressDeadlineSeconds`:
60s (first set at 120s, tightened the same day), or 300s for restock-radar's iSCSI volume, against start times measured on the
live pods of 2–3s (15s for restock-radar, volumes included). A rollout that can't finish now turns the app Degraded in 1 to 5
minutes instead of 10. A read-only
server-side diff against the cluster showed exactly those fields and nothing else. Other Deployments without a readiness probe
(ntfy, ntfy-alertmanager, searxng, unpoller, network-optimizer, its InfluxDB) were done next, see the entry below; the
convention is in [`../docs/adding-an-app.md`](../docs/adding-an-app.md).

## Readiness probes everywhere we can, and a cluster-wide progress deadline

**Done (2026-10-18).** Of 65 workloads, 38 had a readiness probe on every container; the rest were audited. Probes were added
where an endpoint was verified on the live pod and doesn't depend on anything external: ntfy, ntfy-alertmanager, searxng,
unpoller, network-optimizer (main container), InfluxDB, and, through ArgoCD's own values, its ApplicationSet controller,
notifications controller and Redis. Kubernetes has no cluster-wide setting for `progressDeadlineSeconds` (hardcoded 600s), so a
built-in `MutatingAdmissionPolicy` (GA in this cluster's v1.37) now lowers it to 180s for every Deployment that doesn't set its
own, with an annotation override for Helm charts, used for hubble-relay (98s to Ready, measured once during the Cilium sync that
restarted every agent). Start times were measured on all 49 Deployments: 48 are 1 to 55s. Fast apps got 60s; Home Assistant, Scrypted, zigbee2mqtt, matter-server, InfluxDB and
network-optimizer got longer values because their own startup budgets reach or exceed 180s. Home Assistant's and Scrypted's
were 10 minutes (sized for the 2026-10-01 cutover) and were cut to 5 and 3 after checking 10 days of real start times (25 to 55s
and 27s); zigbee2mqtt's, matter-server's and InfluxDB's 5 minutes were cut to 2, 2 and 3 the same day (9s, 19s and about 10s to
Ready on one recorded start each; InfluxDB logs "Listening" 2s after it starts, with 14GB in 131 shards). All of it rolled out cleanly: the probes and
the policy were synced that day, the budget cut went out with its merge, every pod came back Ready, and a test message through
ntfy went out. The policy was tested live on a scratch
namespace (the test found a flaw, fixed before merging) and everything was checked against the cluster with read-only
diffs. What was skipped and why is in [`../argocd/README.md`](../argocd/README.md#readiness-probes-and-a-cluster-wide-progress-deadline-added-2026-10-18).

## Platform alerts: certificate expiry, flapping containers, stale CronJobs

**Done (2026-10-18).** An audit of what the cluster's own history showed the stock rules missing turned up three blind spots,
now covered in the `deploy-alerts` Application ([`../argocd/README.md`](../argocd/README.md#platform-alerts-added-2026-10-18)).
cert-manager wasn't scraped at all, so nothing watched the wildcard certificate that fronts every app; it now has a PodMonitor
(plus a network-policy rule for the scrape) and five rules, the earliest of which fires when a renewal is overdue, weeks before
anything breaks. `ContainerRestartingRepeatedly` catches a container that restarts now and then without crash-looping, which
`KubePodCrashLooping` missed (it fired for about 14 minutes across 10 days that held an 11 hour OOM loop and a 26 minute crash
loop). Three CronJob rules catch a backup or other job that quietly stops running. The workload rules were replayed against 10 days
of real history (two true incidents, no false positives), and all nine rules pass `promtool` tests. The certificate renewal due
2026-11-12 is their first real test. The rest of the audit is in [`READY.md`](READY.md).

## Synthetic checks of the public hostnames

**Done (2026-10-18).** Pod probes see pods, and nothing checked what a client sees. The blackbox exporter now probes, every 60s
from inside the cluster, all 25 hostnames behind the Gateway (DNS, a verified certificate, and Authelia or the app answering),
plus Authelia's, ArgoCD's and Home Assistant's health endpoints and ntfy's `/v1/health` with its body. Four alerts: a route
failing for 5 minutes (one grouped notification when the whole Gateway or Authelia is down), and the certificate the Gateway
*actually serves* expiring in under 14 and 3 days, which checks that a renewed certificate reached the listener, plus missing
results. The modules were prototyped against the live endpoints, with cases that must fail. The first deployment then showed two
problems, both fixed the same day: Prometheus wasn't selecting the Probes at all (it needed `probeSelectorNilUsesHelmValues:
false`), and the exporter, as a pod covered by the namespace's default-deny, was answered with 403 by almost every backend, because
Cilium's Gateway checks each backend's ingress policy against the pod's own identity. It now runs on the host network (200 on all
three workers, and all 25 hostnames succeed with 403 no longer accepted), which is the one design cost worth remembering: its
port is open on the node. The same change fixed a bug in the certificate alerts: their scrape needed `honorLabels` so each alert
names the certificate's real namespace. See
[`../argocd/README.md`](../argocd/README.md#synthetic-checks-added-2026-10-18).

## Radar added beside Headlamp

**Done (2026-10-10).** [Radar](https://radarhq.io) runs at `radar.jakerobb.org` from its official Helm chart, with native
OIDC against Authelia. It impersonates the logged-in user, so Kubernetes RBAC (the existing `oidc-admin` binding) decides
what you can do, unlike Headlamp's shared cluster-admin ServiceAccount. Exec, port-forward and Helm writes are off.
Details, including the privileged-ServiceAccount trade-off and the secrets steps:
[`../argocd/README.md`](../argocd/README.md#radar-deployed-2026-10-10).

## Homepage retired; Glance is the dashboard

**Done (2026-10-10).** After more than a week of using Glance exclusively, Homepage was removed (Application,
`manifests/homepage/`, the widget-credential ExternalSecrets, its Authelia `ReferenceGrant` entry, and the
`gethomepage.dev/*` annotations on every other app's route) and Glance moved from `glance.jakerobb.org` to
`home.jakerobb.org`. The old Glance hostname and its Authelia rule are gone. Details:
[`../argocd/README.md`](../argocd/README.md#glance-deployed-2026-09-23-the-homelab-dashboard-since-2026-10-10).

## Jump box swap (4GB Pi becomes rpi5-1; the 16GB Pi becomes talos-worker-3)

**Done (2026-10-06).** The 1TB SSD that holds rpi5-1's OS and data moved to a new 4GB Raspberry Pi 5, which kept the name
`rpi5-1`, the SSH host keys, `.2`, the cron jobs and the secrets. The old 16GB Pi got a fresh 256GB NVMe and joined as
`talos-worker-3` (`.35`). Runbook, with the real timeline and gotchas folded in: [
`../docs/jump-box-swap.md`](../docs/jump-box-swap.md). Worker details:
[`../talos/README.md`](../talos/README.md#additional-worker-talos-worker-3-added-2026-10-06).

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

## ESO auto-restart on a wedged 1Password client

**Done (2026-10-07).** [`../manifests/eso-restarter/`](../manifests/eso-restarter/README.md), a CronJob every 5
minutes, restarts ESO when its 1Password client is wedged (`wasm error: out of bounds memory access` in ExternalSecret
events; root cause in `FUTURE.md`). It publishes a "restarting" ntfy notice, then replaces it (same sequence id) with
"ESO is back" once the ExternalSecrets resync. The `ExternalSecretNotSynced` alert text now says so. Not yet exercised
by a real wedge, so check the first one (see `FUTURE.md`).

## rpi5-1 mail-alert reliability (msmtpq)

**Done (2026-09-25).** rpi5-1's `sendmail` is now a thin wrapper around Debian's bundled `msmtpq`
([`../scripts/msmtpq/`](../scripts/msmtpq/)), installed with `dpkg-divert` so `msmtp-mta` upgrades can't undo it. When
the relay is unreachable, cron `MAILTO` alerts (such as the etcd-backup failure alert) are queued instead of dropped,
and a `*/15` cron job flushes the queue. Kept deliberately on rpi5-1, independent of the cluster. Verified by queueing
a send through a stub that always fails, then flushing it, and by sending end-to-end through cron's real `MAILTO` path.
Details: [`../docs/email-alerts.md`](../docs/email-alerts.md#queuing-when-the-relay-is-unreachable-msmtpq).

## Slow DNS in rpi5-1's Compose containers

**Done (2026-09-28).** External lookups from Compose bridge containers took about 4s, and some containers
(`zigbee2mqtt`, `nut-webui`) couldn't resolve external names at all. dockerd logged ~700 `failed to query external DNS`
errors a day. Cause: Unbound listened on `interface: 0.0.0.0`, so the kernel chose the source address of its UDP
replies from the route back to the client. A bridge container querying `192.168.102.2` got its answer from
`172.18.0.1` and dropped it. TCP was unaffected. The mounted `docker-compose/resolv.conf` hid this by falling back to
`172.18.0.1` after Docker's embedded DNS timed out. Fix: `interface-automatic: yes` in
[`../docker-compose/unbound/custom.conf.d/local.conf`](../docker-compose/unbound/custom.conf.d/local.conf), and removed
the `resolv.conf` workaround mounts so bridge containers use Docker's embedded DNS as intended. Host-network containers
still mount `resolv-host.conf`.

## rpi5-1 desktop cleanup (jump box prep)

**Done (2026-09-27).** First host-cleanup step toward rpi5-1's future as a jump box-only 4GB Pi (see
[`HARDWARE.md`](HARDWARE.md)). Purged the desktop extras: CUPS/hplip/sane and the printer drivers, wayvnc, RealVNC and
rpi-connect (GUI access is through the hardware KVM now), gvfs, pipewire/wireplumber/pulseaudio, xdg-desktop-portal,
rtkit, ModemManager and squeekboard, then ran `apt autoremove --purge`. That also removed the old 6.12.87 kernel; the Pi
runs 6.12.109, with 6.12.93 kept as a fallback. The minimal desktop stays (labwc, pcmanfm, wf-panel-pi, lightdm).
Bluetooth and avahi stayed until the 2026-10-06 jump box swap, then went too. The default target is now
`multi-user.target`, which frees roughly 550MB. For the GUI, run `sudo systemctl start lightdm`. tty1 autologins as
`jakerobb` (`getty@tty1.service.d/autologin.conf`), so the KVM console goes straight to a shell with passwordless sudo.

## Documentation site (docs.jakerobb.org)

**Done (2026-09-28). Goes live when merged.** The repo's Markdown, rendered with MkDocs Material, behind Authelia
forward-auth, with a tile on Homepage. Every `*.md` file in the repo is a page, read from where it already lives, and
the pod rebuilds itself within 5 minutes of each merge to `main`. CI builds the site with `--strict` on every PR, so
broken links and anchors fail the PR. Building it found and fixed four broken links in the existing docs. Also added
three new pages as the site's entry points: [How it fits together](../docs/overview.md),
[Getting access](../docs/access.md) and [Troubleshooting](../docs/troubleshooting.md). Design and trade-offs:
[`../argocd/README.md`](../argocd/README.md#docs-site-added-2026-09-28).

## Ingress (Gateway API)

**Done** — decided and deployed 2026-09-13, using Gateway API (Cilium's built-in implementation) instead of a separate
ingress-nginx-style controller; see [
`../talos/README.md`](../talos/README.md#ingress-gateway-api-decided-and-deployed-2026-09-13). TLS decided too:
cert-manager + Let's Encrypt DNS-01 against Cloudflare, real publicly-trusted wildcard cert for `*.jakerobb.org`, plus
`external-dns`
auto-creating DNS records — see [`../argocd/README.md`](../argocd/README.md#dns--tls-decided-2026-09-13). First real
`HTTPRoute` is ArgoCD's own UI (`argocd.jakerobb.org`).

## ArgoCD

**Base setup done** — decided and deployed 2026-09-13, installed via Helm (app-of-apps pattern, fully automated sync)
into this same repo rather than a paired one; see [`../argocd/README.md`](../argocd/README.md). SSO via Authelia added
2026-09-13 too (see "Authelia SSO" below). Ongoing by nature:
real workloads keep getting added under `argocd/apps/` as other backlog items get built out.

## Authelia SSO

**Fronting ArgoCD only — done 2026-09-13.** Single-pod Authelia (SQLite + in-memory sessions, no Postgres/Redis) via
real OIDC against ArgoCD's native OIDC-client support; see [
`../argocd/README.md`](../argocd/README.md#authelia-sso-decided-2026-09-13). Also stood up `local-path-provisioner` as
the cluster's first `StorageClass`
— first PVC-backed workload under ArgoCD's `prune: true`, so its reclaim policy was deliberately set to `Retain`. It was
a deliberate bridge until real HexOS-backed storage landed (see "HexOS storage" below); `hexos-iscsi`
has since superseded it as the cluster's default `StorageClass`, and Authelia itself was migrated onto `hexos-iscsi`.
Remaining, not covered by this entry: adding an `access_control` rule (and per-app OIDC/forward-auth)
as each Compose workload actually migrates into the cluster — tracked as an open item.

## Metrics: instant metrics (metrics-server + kube-prometheus-stack)

**Done.** `metrics-server`
([`../argocd/README.md`](../argocd/README.md#metrics-server-decided-and-deployed-2026-09-17))
covers the Kubernetes Metrics API (`kubectl top`). Turns out that alone wasn't enough for OpenLens's own graphs/usage
bars — those are Prometheus- backed specifically, confirmed directly by OpenLens itself when it wasn't there yet — so
`kube-prometheus-stack`
([`../argocd/README.md`](../argocd/README.md#kube-prometheus-stack-decided-and-deployed-2026-09-17))
was added too (Grafana still off; Alertmanager was off initially but has since been enabled — see "Alerting" below).
Remote-writing to a proper timeseries database instead of relying on Prometheus's own short-lived (10-day) local storage
is still open, tracked separately.

## Log and Metrics aggregation (SigNoz)

**Done (2026-09-22).** Replaces the "re-evaluate what solutions make sense"
placeholder — landed on [SigNoz](https://signoz.io) (logs/metrics/traces in
one stack), running on a new third worker,
[`talos-worker-mbp`](../talos/README.md#additional-worker-talos-worker-mbp-added-2026-09-22)
(a temporary UTM VM on an idle MacBook Pro, deliberately disposable — every
stateful piece is on `hexos-iscsi`). Full writeup, every gotcha found, and
the corrected metrics-ingestion approach (federation, not remote_write — the
original assumption didn't hold up) are in
[`../argocd/README.md`](../argocd/README.md#signoz-decided-and-deployed-2026-09-22).
Ship-pod-and-node-logs and remote-write-to-a-proper-timeseries-database are
both closed: `signoz/k8s-infra`'s DaemonSet tails container logs
cluster-wide, and `kube-prometheus-stack`'s Prometheus is federated into
SigNoz's ClickHouse-backed store rather than relying on its own 10-day local
retention. `kube-prometheus-stack` itself stays in place — Alertmanager and
its ntfy routing are untouched, and Headlamp's Prometheus plugin (confirmed
viable against SigNoz's real Prometheus-API-compatible endpoint, not yet
switched over) is the only path that could eventually make it removable.
Storage validated with a real `fio` benchmark before trusting
`hexos-iscsi` for ClickHouse's latency-sensitive workload (~3000 IOPS/
direction, ~1.3ms average latency — see the linked writeup for full
numbers). Not done: piping rpi5-1's own Compose-host logs (Vector) into the
same collector — explicit follow-up, not started.

## Proxmox host config backup

**Done — deployed and running since 2026-09-11.** Daily cron on the Proxmox host itself tars up `/etc/pve`, network
config, apt sources, and chrony config, and ships it to rpi5-1 over a restricted SSH key (file transfer only, no
shell). See [`../docs/proxmox-config-backup.md`](../docs/proxmox-config-backup.md).

## etcd / control-plane backups

**Done.** Daily `talosctl etcd snapshot` via
[`../scripts/etcd-snapshot-backup.sh`](../scripts/etcd-snapshot-backup.sh), stored on rpi5-1 (`~/backups/etcd`, 30-day
retention) and synced to a dedicated, scoped-key B2 bucket (added 2026-09-21). Restore procedure confirmed working
2026-09-21 with a full live drill against production — see
[`../docs/etcd-backup.md`](../docs/etcd-backup.md#restore) for the runbook, timeline, and quorum-safety mechanics.
Ongoing: a quarterly restore drill runs automatically (scheduled Claude task, first Saturday of Mar/Jun/Sep/Dec) — see
[`../skills/etcd-restore-drill/instructions.md`](../skills/etcd-restore-drill/instructions.md).

## HexOS storage

**Done — started 2026-09-13, iSCSI path completed 2026-09-15.**
Pool (`data`, ~4TB usable — the T500 ended up as a dedicated ZFS log device rather than striped capacity, see [
`../docs/hexos-install.md`](../docs/hexos-install.md#6-pool--share-setup-gui-only-hexos))
created, iSCSI service enabled with a Portal + Initiator Group configured. Both Talos workers upgraded in place
(`talosctl upgrade`) to a schematic with the `siderolabs/iscsi-tools`
extension, plus a `kubelet.extraMounts` patch for `/etc/iscsi`/`/var/lib/iscsi`
(kubelet runs in its own mount namespace on Talos and doesn't see host paths by default, even real ones) — see
[`../talos/README.md`](../talos/README.md#iscsi-tools-extension-added-2026-09-15).
`democratic-csi` (TrueNAS iSCSI driver) deployed via ArgoCD against
`data/k8s-iscsi` — see
[`../argocd/apps/democratic-csi/`](../argocd/apps/democratic-csi/application.yaml). Verified end-to-end with a throwaway
PVC: dynamic provisioning, and clean detach/reattach with data intact when force-moved to the other worker node.
`hexos-iscsi` is now the cluster's **default StorageClass**
(`local-path-provisioner` demoted, kept around for node-local use cases). Authelia migrated onto it as the first real
workload (clean start, not a data migration — see `argocd/apps/authelia/application.yaml`).

Also found and fixed a real bug along the way, unrelated to HexOS itself but uncovered by finally exercising external
Gateway access post-migration: the Cilium `CiliumL2AnnouncementPolicy` had a hardcoded `interfaces: [^eth0$]`
that never matched the Talos workers' actual `ens18` NIC, so the LB IP silently never answered ARP — see
[`../talos/README.md`](../talos/README.md#ingress-gateway-api-decided-and-deployed-2026-09-13)
(gotcha entry, 2026-09-15).

**P3 Plus data restored from B2 and verified (2026-09-20).** Mounted the
`data/shared` NFS export (see [`../docs/hexos-install.md`](../docs/hexos-install.md#6-pool--share-setup-gui-only-hexos))
on the Intel MacBook Pro and ran `rclone copy p3plus-b2:p3plus-archive-temp`
down onto it (~14h50m for 1.33TiB/318821 files — mostly small Photos Library files, which dominate transfer time far
more than raw bandwidth). `rclone
check` afterward: 0 differences, 318821 matching files.

**NFS / ReadWriteMany path completed (2026-09-25).** `hexos-nfs` `StorageClass` from a second democratic-csi release
([`../argocd/apps/democratic-csi-nfs/`](../argocd/apps/democratic-csi-nfs/application.yaml), `freenas-api-nfs` driver):
one dataset + export per PVC under `data/k8s-nfs`, `maproot=root` + `0777`, Server-VLAN-only exports, `Retain`, NFSv4.2,
same SELinux `context=` label and standalone registrar as the iSCSI release. Existing data (`data/shared`) is reached via
a static PV through the same driver instead. Usage, caveats, and the verification procedure are in
[`../docs/nfs-storage.md`](../docs/nfs-storage.md). Verified end-to-end on deploy: two pods on different workers (one
non-root with `fsGroup`, one root) reading each other's files, root `chown` working, refquota enforced at the PVC size
(`Disk quota exceeded` with incompressible data — zeros compress away and don't hit it), dataset/share comments set to
`<namespace>/<pvc>`, a read-only static PV on `data/shared` from the third worker with `supplementalGroups: [3003]`, no
AVC denials on any worker, and the driver's `DeleteVolume` removing its dataset and export cleanly.

The earlier idea of moving InfluxDB's datastore onto `hexos-iscsi` is now moot — the Compose observability stack
(InfluxDB included) isn't being lifted into the cluster as-is; it's superseded by the in-cluster metrics stack instead.

## Talos control-plane installer & firmware fix

**Done.** Control-plane installer switched from the now-inactive `talos-rpi5/installer` to the maintained
`yama6a/talos-raspberry-pi5` fork (2026-09-17), then all 3 Pi5 control planes were upgraded past a Pi5-specific
U-Boot EFI-variable bug that blocked every normal `talosctl upgrade`, fixed with a custom `/bin/installer` image
that swaps the patched `u-boot.bin` directly rather than going through Talos's own (blocked) EFI-variable write
path. Full rationale, the dead ends ruled out first, and the reusable tooling for the next Talos bump are in
[`../talos/README.md`](../talos/README.md#pi-5-u-boot-fix) and
[`../talos/tools/uboot-fix/`](../talos/tools/uboot-fix/).

## Talos cluster reliability fixes

**Done.** A handful of silent (Healthy-looking but actually broken) issues found and fixed on the existing cluster,
each with its root cause and rationale written up in [`../talos/README.md`](../talos/README.md):

- **Kubernetes discovery registry** — two control planes had cluster discovery entirely broken (Kubernetes 1.32+
  tightened node RBAC in a way that broke Talos's legacy discovery mechanism); fixed by disabling it in favor of
  the `service` registry.
- **kube-scheduler / kube-controller-manager metrics** — both bound to `127.0.0.1` by Talos's own default, so
  Prometheus couldn't scrape either one; fixed by explicitly binding `0.0.0.0` (still TLS/auth-protected, so this
  doesn't remove any auth).
- **Control-plane VIP** (`192.168.102.10`) — floats across all 3 control planes via Talos's built-in VIP feature,
  so `kubectl`/OpenLens no longer drop their connection when a single control-plane node restarts.
- **Container log size limits** — made kubelet's previously-implicit `containerLogMaxSize`/`containerLogMaxFiles`
  explicit rather than relying on defaults.
- **Machine-config `install.image` drift** — found stale on all 5 nodes (harmless day-to-day); fixed on both
  workers, deliberately left stale on control planes rather than papered over with a value that would be a
  landmine if it were ever actually used to reinstall one — see talos/README.md for why.

## Alerting

**Done 2026-09-20.** `kube-prometheus-stack`'s Alertmanager is enabled, routed through the `ntfy-alertmanager` bridge to
`ntfy`'s `homelab-alerts`
topic — see
[`../argocd/README.md`](../argocd/README.md#kube-prometheus-stack-decided-and-deployed-2026-09-17). Only `severity` is
mapped to ntfy priority/tags today ([
`../manifests/ntfy-alertmanager/configmap.yaml`](../manifests/ntfy-alertmanager/configmap.yaml)).

## Caddy -> Gateway API (Compose workload migration)

**Done (2026-09-29).** Caddy on rpi5-1 is gone. Every hostname it served, the Compose apps plus LAN devices
(`gateway`, `kvm`, `rack-led`, `modbus-relay`), is an HTTPRoute in `manifests/lan-routes/`, pointing at the backend's
fixed IP. Things that bit along the way: ArgoCD's default `resource.exclusions` silently skipped the EndpointSlices;
Home Assistant keeps `trusted_proxies` in `.storage/http` and ignores YAML; the KVM loops on plain HTTP, so it now
serves a private-CA certificate and the Gateway talks HTTPS to it; and the IoT VLAN firewall rules had to allow the
whole Server VLAN, not just rpi5-1. The Cloudflare wildcard `*.jakerobb.org`, `caddy.jakerobb.org` and the UniFi
`caddy.lan` entry were deleted by hand. Full writeup:
[`../argocd/README.md`](../argocd/README.md#lan-routes-replacing-caddy-added-2026-09-29).

## Unpoller (Compose workload migration)

**Done (2026-09-28).** The first service moved under the plan in [`READY.md`](READY.md) (ntfy went earlier, on its own).
Unpoller now runs in the cluster and exports Prometheus metrics instead of writing to InfluxDB's `unifi` bucket.
SigNoz federates `{job="unpoller"}` for long-term history. It's stateless and has no UI, so there's no PVC and no
Authelia rule. The InfluxDB history was not migrated. Details:
[`../argocd/README.md`](../argocd/README.md#unpoller-migrated-from-docker-compose-2026-09-28).

Its Grafana dashboards moved to SigNoz as Terraform-managed PromQL dashboards
([`../terraform/signoz/unifi-dashboards.tf`](../terraform/signoz/unifi-dashboards.tf)): unpoller's six stock ones and
the PoE/PDU half of the old Power dashboard, plus the UPS Tower. The Power dashboard's NUT UPS rows followed on
2026-09-29 (see nut-exporter below).

## Mosquitto (Compose workload migration)

**Done (2026-09-30).** Moved to the cluster as a bare Deployment ([`../manifests/mosquitto/`](../manifests/mosquitto/)),
first of the home automation stack. MQTT is raw TCP, so it has its own LoadBalancer VIP, `192.168.102.131`, published
as `mqtt.jakerobb.org` by external-dns, rather than going through the Gateway. Config is unchanged from Compose:
plaintext listener on 1883 and anonymous access, LAN only. Zigbee2MQTT and Home Assistant were repointed at
`mqtt://mqtt.jakerobb.org:1883`, and a Zigbee switch triggering a Home Assistant automation confirmed the whole loop.
The 1Gi PVC holds `mosquitto.db`, which survived a pod restart. The old retained-message DB was not migrated, since
Zigbee2MQTT republishes its state on connect. Adding TLS and credentials would be a separate change touching both
clients.

## Zigbee2MQTT (Compose workload migration)

**Done (2026-10-01).** Moved to the cluster as a bare Deployment ([`../manifests/zigbee2mqtt/`](../manifests/zigbee2mqtt/)),
third of the home automation stack. The Zigbee coordinator is a network radio, so nothing is hardware-pinned. State is a
1Gi PVC (device database, coordinator backup, `configuration.yaml`), and an init container holds the pod back until
`scripts/zigbee2mqtt-cutover/restore.sh` has copied the old data in. That gate matters: Zigbee2MQTT started without a
config would write `network_key: GENERATE` and form a new network on the coordinator, orphaning every paired device.
The script also checks the cluster Secret's network key against the old config before releasing the pod. The key lives in
a 1Password-backed ExternalSecret and reaches the app as a `!secret` reference rather than an env var, because
Zigbee2MQTT's `write()` persists env overrides into the config file. Zigbee2MQTT resumed the existing network with all
14 devices and no re-pairing, and a Zigbee lamp turned on from Home Assistant confirmed the full path. Home Assistant
needed no change, since it only talks to MQTT. The web UI is behind Authelia forward-auth at `zigbee.jakerobb.org`.
`configuration.yaml` (with the device names) now lives only on the PVC and no longer in git. Details and the cutover
steps: [`../argocd/README.md`](../argocd/README.md#zigbee2mqtt-migrated-from-docker-compose-2026-10-01). The old data on
rpi5-1 is deleted on a schedule, see [`FUTURE.md`](FUTURE.md).

## matter-server (Compose workload migration)

**Done (2026-10-01).** Moved to the cluster as a bare Deployment ([`../manifests/matter-server/`](../manifests/matter-server/)),
last of the standalone home automation services. It runs on the host network, because Matter discovery is mDNS multicast
plus IPv6 and neither crosses the pod network, in a namespace labeled `privileged` since Talos enforces `baseline`. The
container picks its mDNS interface from the node's default route at start, so it works on any worker whatever its NIC is
called (it landed on the mbp, `enp0s1`) without per-node config. It runs non-root with all capabilities dropped. State is a
1Gi PVC (the fabric, `chip_*.ini`, PAA certs) behind the same restore-gate init container as Zigbee2MQTT, released by
`scripts/matter-server-cutover/restore.sh`. Home Assistant is still in Compose, so it reaches the server through a pinned
LoadBalancer VIP, `192.168.102.133`, published as `matter.jakerobb.org`. The Matter integration has no UI field for the
server URL, so it was changed in `.storage/core.config_entries` with Home Assistant stopped (backup alongside as
`core.config_entries.pre-matter-url`). The thermostat reconnected with no re-commissioning. No Bluetooth commissioning is
available from the pod, which is why `/run/dbus` is gone; use the Home Assistant phone app, or share from another
ecosystem. Two gotchas: the 8.1.1 and 8.1.2 GitHub releases of python-matter-server have no image on ghcr, so the tag
is pinned to 8.1.0 until they're published, and the first deploy sat in `ImagePullBackOff` because of that. Details and
the cutover steps: [`../argocd/README.md`](../argocd/README.md#matter-server-migrated-from-docker-compose-2026-10-01). The old
data on rpi5-1 is deleted on a schedule, see [`FUTURE.md`](FUTURE.md).

## Home Assistant (Compose workload migration)

**Done (2026-10-01).** Moved to the cluster as a bare Deployment ([`../manifests/homeassistant/`](../manifests/homeassistant/)),
the last of the home automation stack. It runs on the host network (HomeKit bridges on ports 21064-21076 are advertised over
mDNS, and Apple TV, HEOS, Denon, Lutron, ESPHome and the rest are found by multicast), in a `privileged`-labeled namespace,
with no node affinity (it landed on the mbp). Same image as Compose (2026.9.4) so the move and a version bump didn't
overlap. It runs as root with default capabilities, since the image's s6 init needs it, and `privileged`, the Pi's
`/dev/ttyAMA0`/`/dev/serial0`, `/run/dbus` and the unused NUT password variable are gone. `/config` is a 5Gi PVC seeded
once from the old directory (about 280Mi: the registry and `.storage`, HomeKit pairing identities, HACS, the recorder
database, the Lutron key), behind the same restore-gate init container, released by
`scripts/homeassistant-cutover/restore.sh`. Home Assistant owns its UI-edited files from now on, so git isn't
authoritative for them; a nightly CronJob backs `/config` up to a `hexos-nfs` PVC (14 days; the database is left out).
The route is now a Service pointing at the pod (still not behind Authelia, since the companion app can't log in through it).
Because Envoy reaches the pod from a pod address instead of a node address, the restore script adds `10.244.0.0/16` to
`trusted_proxies` in `.storage/http`. Home Assistant was down for roughly five minutes, from the old container being removed until the new pod was ready.
All 10 paired HomeKit bridges kept their pairings, but Apple Home showed "No Response" on about half of them for several
minutes until the hub reconnected by itself; no reboot or re-pairing was needed. Matter, Z-Wave JS, MQTT, NUT, the
Apple TVs, HEOS, Lutron, ESPHome, UniFi Protect and the Denon all came back, and the companion app works after updating its
URL. A porch-light motion automation that looked broken was a pre-existing condition problem: the doorbell's own "Is dark"
sensor flips to light on motion, so the automation's first check failed (not a migration issue). Details and the cutover
steps: [`../argocd/README.md`](../argocd/README.md#homeassistant-migrated-from-docker-compose-2026-10-01). Cleanup of the old
directory and the repo's Compose copy is scheduled in [`FUTURE.md`](FUTURE.md).

## Scrypted (Compose workload migration)

**Done (2026-10-02).** Moved to the cluster as a bare Deployment ([`../manifests/scrypted/`](../manifests/scrypted/)),
bridging the UniFi cameras to HomeKit with HomeKit Secure Video. It stayed Scrypted rather than moving to Home
Assistant's UniFi Protect + HomeKit Bridge, because HKSV is a requirement and that path has no HKSV. It runs on the host
network, because each camera is a HomeKit accessory advertised over mDNS, in a namespace labeled `privileged`, like Home
Assistant. State is a 5Gi `hexos-iscsi` PVC (`scrypted.db`, which holds the HomeKit pairing identities, plus `plugins/`)
behind the same restore-gate init container, released by `scripts/scrypted-cutover/restore.sh`. A nightly CronJob backs it
up to a `hexos-nfs` PVC, 14 days. The cameras reconnected in Apple Home with no re-pairing. Gotcha: the Garage camera's
live view wouldn't load, because its UniFi encoding was set to Enhanced (H.265, 4K) and HomeKit needs H.264; Scrypted
passes the stream through (`-vcodec copy`) rather than transcoding it. Setting the camera's encoding to Standard in
Protect fixed it within seconds. It's unclear whether it worked on the Pi, which was never checked before the move. Details and the cutover steps:
[`../argocd/README.md`](../argocd/README.md#scrypted-migrated-from-docker-compose-2026-10-01). The old data on rpi5-1 is
deleted on a schedule, see [`FUTURE.md`](FUTURE.md).

## Z-Wave JS UI (Compose workload migration)

**Done (2026-10-01).** Moved to the cluster as a bare Deployment ([`../manifests/zwave-js-ui/`](../manifests/zwave-js-ui/)),
second of the home automation stack. The Z-Wave controller is a network radio, so nothing is hardware-pinned. State is a
1Gi PVC holding the driver's node cache; an init container holds the pod back until the old store has been copied in,
so the app can't start against an empty cache and re-interview every node. Home ID `0xca18e16e` and both nodes came up
alive without re-interviewing. `settings.json` is seeded once from a ConfigMap and then owned by the app. The S0/S2 and
Long Range keys come from a 1Password-backed ExternalSecret as `KEY_*` env vars; the app crashes at startup if the
`securityKeys` objects are missing from `settings.json` entirely, so the seed carries them empty. The web UI is behind
Authelia forward-auth at `zwave.jakerobb.org`, and the WebSocket server Home Assistant uses has its own LoadBalancer VIP,
`192.168.102.132` (`zwave-ws.jakerobb.org`), unauthenticated and LAN-only as before. Home Assistant was repointed, and
toggling a Z-Wave outlet from it confirmed the full path, including a secure command. Details and the cutover steps:
[`../argocd/README.md`](../argocd/README.md#zwave-js-ui-migrated-from-docker-compose-2026-10-01). The old store on
rpi5-1 is deleted on a schedule, see [`FUTURE.md`](FUTURE.md).

## nut-exporter: NUT relay and web UI (Compose workload migration)

**Done (2026-09-29).** `nut-influx-relay` and `nut-webui` were replaced rather than moved. The relay itself was renamed
nut-relay and gained a Prometheus output alongside its InfluxDB one; in that mode it now runs in the cluster and reads
both UPSes: the rack UPS from `nut-upsd`, which stays on rpi5-1 because the UPS is on its USB, and the UniFi UPS Tower
directly. DRuggeri/nut_exporter was tried first and can't read the Tower (its NUT client chokes on the Tower's `ERR`
replies). SigNoz federates `{job="nut-exporter"}`, and the Power dashboard has a section per UPS. New ntfy alerts cover
on-battery, low battery, overload and a UPS going quiet. The InfluxDB history was not migrated. Details:
[`../argocd/README.md`](../argocd/README.md#nut-exporter-replaced-composes-nut-relay-and-web-ui-2026-09-29).

## NetworkOptimizer (Compose workload migration)

**Done (2026-09-28).** The `optimizer` and `network-optimizer-speedtest` Compose services now run as one two-container
pod ([`../manifests/network-optimizer/`](../manifests/network-optimizer/)). The SQLite data was copied into a
`hexos-iscsi` PVC. The web UI is at `optimizer.jakerobb.org` through the Gateway, with login federated to Authelia over
the app's own OIDC support rather than forward-auth. The speed test and iperf3 server bypass the Gateway on a dedicated
L2 LoadBalancer IP (`192.168.102.129`, `speedtest.jakerobb.org`). Workers now carry a
`homelab.jakerobb.org/nic-speed-mbps` label; the pod prefers 10GbE nodes, and a new 10GbE-only L2 policy keeps the MBP
from announcing that IP. Evaluated the same day and kept. iperf3 reaches about 9 Gbps each way from a 10GbE client, and
host networking measured no faster. Path analysis works once `HOST_IP` is the node's IP; the one remaining gap is an
upstream bug with VMs behind a Proxmox host. Details:
[`../argocd/README.md`](../argocd/README.md#networkoptimizer-migrated-from-docker-compose-2026-09-28).

## modbus-controller (Compose workload migration)

**Done (2026-09-30). Goes live when merged.** The `modbus-controller` Compose service now runs as a single-replica
Deployment ([`../manifests/modbus-controller/`](../manifests/modbus-controller/)), behind Authelia forward-auth at
`modbus.jakerobb.org`. It's stateless: the five program files moved from `docker-compose/modbus-programs/` into a
Kustomize-generated ConfigMap, so editing one rolls the pod. Host networking was only a workaround for the Compose DNS
problem fixed on 2026-09-28; in the cluster, `modbus.lan` resolves through CoreDNS. The old `lan-routes` entry is gone.
Details: [`../argocd/README.md`](../argocd/README.md#modbus-controller-migrated-from-docker-compose-2026-09-30).

## change-detection and browserless (Compose workload migration)

**Done (2026-10-05).** Moved to the cluster as two bare Deployments in one namespace
([`../manifests/change-detection/`](../manifests/change-detection/)). It stays changedetection.io plus Browserless: three
watches remain (the changedetection.io changelog, `ui.com/us/en/whats-new` and `smarthomeshop.io`'s UltimateSensor), two of
which need the browser. The 30 UniFi store watches were dropped, since [restock-radar](../argocd/README.md#restock-radar-new-deployed-2026-10-05)
replaced them. The datastore, with the three watches' snapshot history, was copied into a 2Gi `hexos-iscsi` PVC behind the
restore-gate init container, released by `scripts/change-detection-cutover/restore.sh`; a nightly CronJob backs it up to
`hexos-nfs`. Browserless, which had listened unauthenticated on `0.0.0.0:3000` on the Pi, is now reachable only from the
app's pod (network policy) and can only reach public addresses; the app's port is no longer open on the Pi at all, and it's
behind Authelia as before. That closed the "Secure browserless" and "Secure ChangeDetection" hardening items.
Notifications go to ntfy via the in-cluster Service. Details and the cutover runbook:
[`../argocd/README.md`](../argocd/README.md#change-detection-migrated-from-docker-compose-2026-10-05).

## Compose observability stack retired

**Done (2026-10-01).** SigNoz replaced the Compose InfluxDB, Grafana and VictoriaLogs. Telegraf on rpi5-1 now sends
every metric to SigNoz over OTLP and nothing to InfluxDB, minus `procstat` (about 80% of the volume, one series per
process) and Telegraf's own `internal_*`; its Docker input keeps only the compose service label. Vector's three
VictoriaLogs sinks were dropped after its OTLP transforms were brought to parity (`image`, `container_created_at`, and
every UniFi and journald field as attributes). Grafana's only alert, packet loss on rpi5-1's two interfaces, became a
Terraform-managed SigNoz rule that notifies through ntfy-alertmanager
([`../terraform/signoz/alert-packet-loss.tf`](../terraform/signoz/alert-packet-loss.tf)); SigNoz's rules and
notification-channel APIs were opened to the Terraform service account's key in `argocd/apps/signoz/httproute.yaml`.
`unifi_device_capacity` was dropped, since unpoller already reports PoE budgets. The `grafana.jakerobb.org` and
`logs.jakerobb.org` routes, their Authelia rules and Homepage and Glance tiles went with them. History in InfluxDB and
VictoriaLogs was not migrated. The old data was left on rpi5-1 (`~/docker/influxdb/`, `~/docker/grafana/`, and the
`docker_victorialogs-data` volume); delete it when you're sure. `INFLUXDB_ADMIN_PASSWORD` and `INFLUXDB_ADMIN_TOKEN`
were kept in `docker-compose/.env.sops.env` for NetworkOptimizer's in-cluster InfluxDB (restored from that
instance's metadata), then deleted from it on 2026-10-01. They're still in git history if the admin login is ever needed.

## NetworkOptimizer's own InfluxDB

**Done (2026-09-29).** NetworkOptimizer's Flux queries had grown the shared Compose InfluxDB to 12.9G RSS earlier that
day, starving rpi5-1 and taking LAN DNS down with it. The app now has its own InfluxDB 2.9.1 in its namespace
([`../manifests/network-optimizer/`](../manifests/network-optimizer/)), with memory caps and a 30Gi `hexos-iscsi` PVC.
All of its history came across: a `--full` backup and restore (bucket IDs, org, `admin` and the app's token unchanged,
so only the app's InfluxDB URL changed), then the points written between the backup and the URL switch, copied as line
protocol. Record counts matched the source. `influxdb.jakerobb.org` moved to it. Renovate holds it below 3.0 because the
app needs Flux ([`FUTURE.md`](FUTURE.md#influxdb-2x-pin--3x)). Prometheus instead was evaluated and rejected: the app's
76 Flux queries would be a multi-week upstream rewrite. Details:
[`../argocd/README.md`](../argocd/README.md#its-own-influxdb-added-2026-09-29).

**Done (2026-10-01).** Moved both containers off `2.9.0-preview7` to the stable 2.9.0 release (shipped 2026-09-29). The
preview had been pinned since 2026-09-24 to test a feature the developer asked for, and Renovate couldn't move it
because it treats `-previewN` as a variant suffix. Renovate tracks the tags normally from here.

## ntfy (Compose workload migration)

**Done 2026-09-20.** Migrated off the RPi5 16GB's Docker Compose stack into the cluster — see
[`../argocd/README.md`](../argocd/README.md#ntfy-migrated-from-docker-compose-2026-09-20).

## Homepage dashboard widgets

**Done (2026-09-18).** Weather (Open-Meteo), Proxmox host CPU/mem, HexOS/TrueNAS disk usage, and UniFi Controller
(top-bar uptime/WAN/LAN/WLAN status) are all wired in and confirmed working (`argocd/apps/homepage/configmap.yaml` +
`deployment.yaml`), secrets encrypted
(`argocd/secrets/{proxmox-api-token,truenas-api-key,unifi-credentials}.homepage.sops.yaml`). Confirmed hosts:
`https://proxmox.lan:8006` (node name still the terraform *default*, `proxmox_node_name` — unconfirmed),
`http://truenas.lan` for the widget's own API calls vs. `https://local.hexos.com/dash` for the tile's click-through link
(two different things — see the comment in configmap.yaml). Remember to `sops -d ... | kubectl apply -f -` each once
pushed (no KSOPS yet, applied out-of-band like every other secret here).

The rpi5-1 CPU/mem widget (Glances) was deliberately deferred rather than shipped with the rest of this.

## Gateway API forward-auth (Cilium ExternalAuth filter)

**Done — wired up 2026-09-15, confirmed working live.** Cilium added a native, Gateway-API-standard way to delegate
auth to an external service (`ExternalAuth` HTTPRoute filter, GEP-1494) using the same `ext_authz` protocol Authelia
already speaks — shipped in **Cilium 1.20.0**; see [
`../talos/README.md`](../talos/README.md#cilium-version-management) for how the cluster's Cilium version is tracked
and upgraded. Needed for any Compose workload that
doesn't have its own OIDC support (most of them — NetworkOptimizer, change-detection, VictoriaLogs, etc.), since
Authelia's OIDC provider only directly helps apps that speak OIDC themselves (like ArgoCD/Grafana).

The dashboard app (`argocd/apps/homepage/`) was the pilot: its `HTTPRoute` carries an `ExternalAuth` filter
pointing at Authelia's `/api/authz/ext-authz/` endpoint (field shape verified live against this cluster's CRDs, see the
comment in `homepage/httproute.yaml`), plus the `access_control` rule and `ReferenceGrant` it needs
(`argocd/apps/authelia/application.yaml` and `referencegrant.yaml`). Confirmed working end-to-end post-sync (external
curl against `home.jakerobb.org`), and has been running well for days since. Authelia's `ext-authz` authz endpoint
works with zero explicit `server.endpoints.authz` config, as assumed going in. Second use added 2026-09-18 for
`argocd/apps/searxng/` (same filter/`access_control`/`ReferenceGrant` pattern), also confirmed live. Add the same
filter to each other protected app's `HTTPRoute` as it migrates.

## Homepage TrueNAS widget: JSON-RPC API

**Done (confirmed 2026-09-23).** Was parked in FUTURE waiting for Homepage support for HexOS/TrueNAS's JSON-RPC 2.0 /
WebSocket API, because the REST API is removed in HexOS v26.04. Homepage added that support in January 2026
([gethomepage/homepage#6161](https://github.com/gethomepage/homepage/pull/6161), widget `version: 2`). It ships in
v2.4.0, which is what's deployed, and `manifests/homepage/configmap.yaml` (since removed)
already sets `version: 2` on the `truenas` widget. Homepage's logs showed no TrueNAS errors over 24h, so the widget is
already on the new API and a HexOS upgrade past 26.04 won't break it.

## GHA Terraform automation

**Done (2026-09-24).** `terraform/proxmox` is planned on every PR that touches it and applied on merge to `main`, by
[`../.github/workflows/terraform-proxmox.yml`](../.github/workflows/terraform-proxmox.yml), with plan/apply output in
the job summary. It runs on a self-hosted runner on the jump box, not in-cluster via ARC, because this Terraform
manages the VMs the cluster's workers run on. The runner runs as an unprivileged `gha-runner` user with its own age key,
which can decrypt only `terraform/**/secrets`. State moved from local disk on rpi5-1 to the B2 bucket
`jakerobb-homelab-tfstate`. B2 can't do Terraform's native state locking, so `tf.sh` takes a host-level `flock`
instead, and all runs happen on the jump box. The public repo is protected by running the plan job only for same-repo
PRs and requiring approval for all outside contributors' workflow runs. The first CI applies were no-ops, as expected.
Runbook: [`../docs/gha-terraform.md`](../docs/gha-terraform.md).

The same effort added a `lint` workflow ([`../.github/workflows/lint.yml`](../.github/workflows/lint.yml),
GitHub-hosted, no secrets) with four checks: every `*.sops.*` file is really encrypted
([`../scripts/ci/check-sops-encrypted.py`](../scripts/ci/check-sops-encrypted.py)), the Renovate config is valid in
strict mode, and `shellcheck` and `actionlint` pass.

## CI: render and validate Kubernetes manifests

**Done (2026-09-24).** The `Kubernetes manifests` job in [`../.github/workflows/lint.yml`](../.github/workflows/lint.yml)
runs [`../scripts/ci/render-manifests.py`](../scripts/ci/render-manifests.py) to render everything ArgoCD would apply,
then validates the output with `kubeconform` against Kubernetes and CRD schemas (Gateway API, cert-manager, Cilium, and
so on). The script runs `helm template` on each Helm-based Application under `argocd/apps/` with its own
chart/version/values, and includes the raw YAML under `manifests/` as well. The payoff is that a breaking Renovate chart
bump now fails on its PR instead of showing up after merge as an unhealthy ArgoCD app. The job passed on the PR that
added it ([#17](https://github.com/jakerobb/homelab/pull/17)) and on the merge to `main`. It runs on a GitHub-hosted
runner and needs no secrets.

## Alertmanager inhibit_rules cascade

**Done (2026-09-24). It turned out to be live all along.** The todo item assumed the repo had no `inhibit_rules`, but
the live Alertmanager config already had all four of the chart's default rules. `alertmanager.config` in
`kube-prometheus-stack`'s values is a map that Helm deep-merges, and this repo's `config:` never set `inhibit_rules`,
so the chart's defaults stayed in effect. The rules are now written out explicitly in
[`../argocd/apps/kube-prometheus-stack/application.yaml`](../argocd/apps/kube-prometheus-stack/application.yaml),
identical to the defaults (confirmed by rendering the chart), so a future chart bump can't change them without showing up
in a diff. The comment there explains what each rule does. The main difference from the version sketched in the old todo
item: the critical→warning and warning→info rules match on `alertname` as well as `namespace`, so an unrelated critical
alert doesn't hide a different warning. Info alerts only notify when a warning or critical alert is firing in the same
namespace, which is how the `InfoInhibitor` rule is designed to work.

## Descheduler

**Done (2026-09-24). Goes live when merged.** [`kubernetes-sigs/descheduler`](https://github.com/kubernetes-sigs/descheduler)
chart 0.36.0, in [`../argocd/apps/descheduler/application.yaml`](../argocd/apps/descheduler/application.yaml). It exists
because Kubernetes never rebalances pods that are already running. On 2026-09-22, draining `talos-worker-mbp` for a Talos
reinstall pushed SigNoz's ClickHouse and ZooKeeper onto `talos-worker-1` and `talos-worker-2`. Those two sat at 80-82%
memory while `-mbp` sat at 7%, and the fix was deleting the pods by hand. The comment in the Application covers the full
reasoning. The main decisions:

- **Real usage, not requests.** `LowNodeUtilization` looks at requests unless you tell it otherwise. That is the same
  math the scheduler uses, and it's what caused the problem: the workers were 12-38% *requested* but 78-80% *used*.
  Here it reads real usage from metrics-server instead (`metricsUtilization.source: KubernetesMetrics`).
- **Conservative settings.** It runs as a CronJob at 03:30 America/Detroit, only against worker nodes, with only
  `LowNodeUtilization` and `RemoveDuplicates`. Each run evicts at most 3 pods per node and 5 in total (raised from 2 and 3 on 2026-10-05). A node originally
  counted as underused below 35% on both CPU and memory, and as overloaded above 70% on either one. On 2026-09-27 that
  changed to deviation from the worker average (`useDeviationThresholds`, ±5 points on memory and pod count, no CPU),
  because once the workers went to 8 GiB no node ever passed 70%, and a nearly empty worker-2 never got pods.
- **Stateful pods can be evicted.** All PVCs are on `hexos-iscsi`, so a pod with a volume can move to another node. The
  single-replica ones (ClickHouse, ZooKeeper, Prometheus, Authelia, ntfy) have a short outage while the volume
  re-attaches, which is acceptable at 3:30am. The chart's default protection for local storage is turned off because
  it treats emptyDir as local storage, and ClickHouse, `signoz-0`, Prometheus and most of ArgoCD mount one. Left on, it
  would protect exactly the pods this exists to move. System-critical and DaemonSet pods are still protected.
- **No new PDBs.** For a single replica, `minAvailable: 1` would block both descheduler and `kubectl drain`. The existing
  ClickHouse PDB (`maxUnavailable: 1` on one replica) never blocks anything and was left as is.
- **No ServiceMonitor.** The Job only runs for a few seconds, so Prometheus would never scrape it. To see what it did,
  look for Events with reason `LowNodeUtilization` on the evicted pods (not `Descheduled`; that was wrong here before
  2026-10-05), or read the pod logs from the last few Jobs in the `descheduler` namespace.
- **ntfy on eviction (added 2026-10-05).** A SigNoz alert, "Descheduler evicted pods"
  ([`../terraform/signoz/alert-descheduler.tf`](../terraform/signoz/alert-descheduler.tf)), counts the `Evicted pod`
  lines in the Job's log and pushes to `homelab-alerts` at the lowest priority, for scheduled and manual runs. It says
  how many pods moved, not which; the Job's log has the names. Each run gives two pushes (fired, then resolved).

Checked before merge by building v0.36.0 and running it with `--dry-run` from rpi5-1 against the live cluster, using
the exact policy. With today's usage (workers ~57%, `-mbp` ~25%) it correctly decided there was nothing to do. With
the overload threshold lowered to 50% in a scratch copy, it picked evictions from both small workers and stopped at the
per-node and per-run caps. One behaviour to know about: within a node, pods are evicted in order of lowest priority,
then QoS class (BestEffort first), not largest first. After a big imbalance it can take a few nights to settle, and the
largest pod isn't guaranteed to be the one that moves. The real fix for that is accurate requests, done in "Audit app
memory requests against real usage" below.

## Audit app memory requests against real usage

**Done and live (2026-09-24).** Merged in [#21](https://github.com/jakerobb/homelab/pull/21); the manual steps
(Cilium sync, ArgoCD `helm upgrade`, Talos patch on all three control planes) were applied the same day. The rollout
was interrupted when `talos-worker-mbp` froze partway through (see "Mac host disk alert" below) and finished after it
recovered. Requests were compared against 7 days of
Prometheus history per workload (`container_memory_working_set_bytes` and CPU usage against
`kube_pod_container_resource_requests`), not a single `kubectl top` reading. Before: about 40 containers had no requests
at all, and the cluster requested 7.4Gi total while using far more. The rule used: memory request just above the 7-day
peak, memory limit (where one exists) about 1.5-2x the request, CPU request about p95. No limits were added to
cluster-critical components (Cilium, kube-apiserver), because an OOM kill there is an outage.

What changed:

- **Real problems fixed.** SigNoz's otel-collector was OOM-killed at its 1Gi limit (now 768Mi request / 2Gi limit).
  ZooKeeper sat at ~475Mi against a 512Mi limit (now 512Mi / 1Gi).
- **Big unrequested workloads.** Cilium agent/envoy/operator (`talos/cilium/values.yaml`), Prometheus (2Gi), all of
  ArgoCD (`argocd/install/values.yaml`), SigNoz's k8s-infra otel agent (was the chart's 100Mi, real 65-386Mi by node),
  democratic-csi, cert-manager, external-dns, kube-state-metrics, node-exporter, the prometheus-operator and its
  config-reloader sidecars, local-path-provisioner.
- **Control-plane static pods.** New Talos patch
  [`../talos/patches/control-plane/control-plane-resources.yaml`](../talos/patches/control-plane/control-plane-resources.yaml):
  kube-apiserver 512Mi -> 1536Mi (real 1.3-1.4Gi), controller-manager 256Mi -> 192Mi, scheduler 64Mi -> 96Mi.
- **Small corrections.** Up: authelia, homepage, searxng, ntfy, renovate. Down: headlamp, metrics-server.
- **Left alone.** ClickHouse: its 7-day numbers (CPU throttled, 2.5Gi peak) were from before the 2026-09-23 CPU tuning;
  since then it peaks at 1.35Gi and ~0.2 cores, well inside 2Gi / 500m. The ClickHouse operator's two containers
  (~100Mi together) still have no requests, because the signoz chart has no values key for them. One-shot hook Jobs too.

Consequences worth knowing:

- Projected memory requests with today's placement: control planes 86-90%, worker-1 86%, worker-2 ~97%, mbp 22%. The
  biggest waste on the Pis is the otel agent's 384Mi (sized for mbp's pod count; it uses ~65Mi on a Pi), since a
  DaemonSet can't have per-node requests. If a new DaemonSet ever won't fit on the control planes, look there first.
- With honest requests the scheduler now knows worker-1/-2 are nearly full, so restarted pods will land on mbp. That is
  the intended outcome, but it also means removing `talos-worker-mbp` before the Mac Studio arrives would leave pods
  Pending, where before it would have silently over-packed the small workers.
- The descheduler's `nodeFit: true` checks requests, so its eviction decisions are more accurate now too.
- `KubeMemoryOvercommit` started firing (and did daily): total requests (21.9GiB) exceed what's left if the largest
  node is lost (39.4 - 23.0 = 16.4GiB). That's true, not a bad rule: mbp holds ~58% of cluster memory, and even
  perfectly sized requests (~13.8GiB real usage) would sit just under the line. Routed to Alertmanager's `null`
  receiver on 2026-09-25 until a second large node joined (removed 2026-10-06; see "Jump box swap" above).
- In hindsight, sizing requests at the 7-day *peak* overshot. p95 is the usual basis, with limits or headroom
  covering spikes. The biggest overshoots are per-node DaemonSets sized for mbp (otel-agent 384Mi and cilium-envoy
  128Mi on every node) and the apiserver at 1536Mi. Trimming them is deferred (see `FUTURE.md`).

## Mac host disk alert

**Done and live (2026-09-24).** Merged in [#22](https://github.com/jakerobb/homelab/pull/22) (plus
[#24](https://github.com/jakerobb/homelab/pull/24) for a Telegraf warning), and the MacBook re-bootstrapped;
Prometheus shows the `mac-hosts` target up and both rules loaded. Prompted by
`talos-worker-mbp` going NotReady mid-rollout the same day. The UTM VM's disk file only grows on the Mac as the VM
writes to it. A burst of ~15 image pulls grew it until the MacBook Pro's disk filled, and QEMU paused the VM ("No
space left on device"). Kubelet's image cleanup can't catch this, because it measures the VM's 66GB virtual disk, not
the Mac's free space. Recovery added a second problem: the Talos install ISO had never been detached from the VM
([`../docs/utm-talos-worker.md`](../docs/utm-talos-worker.md) step 7) and was still first in boot order, so deleting
it to free space and then re-attaching it booted the VM into Talos's `haltIfInstalled` guard. Removing the CD drive
fixed that.

The Mac's Telegraf was already reporting the problem to SigNoz: 99.6-99.9% used, under 1GB free, from at least 10:30
that morning. Nothing alerted on it, because SigNoz has no alerting wired up. The fix sends the same metrics to
Prometheus as well:

- Telegraf ([`../scripts/mac-host-metrics/telegraf.conf`](../scripts/mac-host-metrics/telegraf.conf)) gets an
  `outputs.prometheus_client` on `:9273`, alongside its existing OTLP output.
- kube-prometheus-stack scrapes it as the `mac-hosts` job, a static target at the Mac's new DHCP reservation
  `192.168.102.9` (it had been on a `.203` lease).
- `MacHostDiskSpaceLow` fires through Alertmanager → ntfy: warning below 40GiB free for 15 minutes, critical below
  15GiB for 5. Both share an alertname, so the critical one inhibits the warning. A failed scrape shows up as the
  chart's existing `TargetDown` alert.

Runbook: [`../docs/mac-host-metrics.md`](../docs/mac-host-metrics.md) ("Where the data goes", plus a new verification
step for the endpoint and the macOS firewall).

## Cluster secrets via 1Password + External Secrets Operator

**Done and live (2026-09-25).** Merged in [#27](https://github.com/jakerobb/homelab/pull/27). Replaced the old KSOPS
item. Every SOPS file under `argocd/secrets/` used to be applied by hand (`sops -d ... | kubectl apply -f -`) because
ArgoCD couldn't decrypt it. External Secrets Operator now syncs every cluster Secret from a dedicated `homelab-k8s`
1Password vault, using a read-only service account. We chose that over KSOPS, which would have needed the age
private key in-cluster plus Kustomize. Design and runbooks: [`../argocd/README.md`](../argocd/README.md#external-secrets-operator-decided-and-deployed-2026-09-24).

- A one-shot script copied the 16 SOPS files into 13 1Password items, straight from `sops -d` into `op item create`,
  then read every field back to confirm it matched. The two Cloudflare copies were the same token, so they became one
  item. `truenas-api-key.sops.yaml` was never applied and was dead, because democratic-csi embeds the key in its
  driver config. That config is now an ESO template in git, with only the key coming from 1Password. The SigNoz admin
  login went to Jake's Private vault, since nothing in the cluster reads it.
- At cutover, all 14 ExternalSecrets adopted their existing Secrets in place. Every value was checked against its
  SOPS source, and all matched. The `kubectl.kubernetes.io/last-applied-configuration` annotations, which held
  plaintext copies from `kubectl apply`, were stripped afterwards.
- First-sync gotcha: the ExternalSecrets reconciled a few seconds before the `ClusterSecretStore` turned Valid, so
  they all failed and went into retry backoff. A `force-sync` annotation on each fixed it at once.
- ArgoCD's OIDC client secret is now a `$argocd-oidc-authelia:clientSecret` reference, so ArgoCD `helm upgrade`s no
  longer need the SOPS values fragment.
- `argocd/secrets/` now holds only `onepassword-service-account.sops.yaml`, the ESO token that has to be bootstrapped
  by hand.

## Domains: Hover -> Cloudflare

**Done (2026-09-27).** All 16 kept domains now use Cloudflare Registrar and Cloudflare DNS, Terraform-managed in
[`../terraform/cloudflare/`](../terraform/cloudflare/) (runbook in its README; plan/apply via GitHub Actions like
`terraform/proxmox`, token `homelab-terraform`).

- **15 parked domains** (moved 2026-09-26): nothing on them was live, so each is an empty zone with "sends no mail"
  records ([`parked.tf`](../terraform/cloudflare/parked.tf)). `jakerobb.me` and `commaspacebitch.com` had been
  delegated to GoDaddy nameservers that no longer answered, so they didn't resolve at all beforehand. When to decide
  whether to keep each one: [`FUTURE.md`](FUTURE.md#revisit-the-parked-domains).
- **`jakerobb.dev`** (moved 2026-09-26/27): real records carried over from Hover
  ([`jakerobb-dev.tf`](../terraform/cloudflare/jakerobb-dev.tf)); dead SendGrid records dropped; SPF fixed (Hover's was
  malformed). Hover's `jake@` → Gmail forward replaced by Cloudflare Email Routing
  ([`jakerobb-dev-email.tf`](../terraform/cloudflare/jakerobb-dev-email.tf)). Expiry now 2030-03-03.
- **Dropped:** `soleman.ski` (Cloudflare doesn't support `.ski` anyway) and `commaspacebitch.com`, auto-renew off at
  Hover; they lapse 2027-09-23 and 2026-12-18.

Gotchas, for next time:
- **At Hover, changing nameservers re-locks the domain.** Change nameservers first, then unlock.
- **Create the Cloudflare zone before switching nameservers.** `jakerobb.dev`'s nameservers moved first and the site
  was down for a few minutes until the zone existed.
- **Email Routing:** the destination address must be verified before a rule can reference it. Provider 5.25.0 crashed
  creating `cloudflare_email_routing_settings` (routing was enabled through the API instead; fixed in 5.26.0). Once
  enabled, routing locks its MX and DKIM records, so any Terraform change to them fails ("managed by Email Routing");
  they're left to Cloudflare via `removed` blocks.
- **Transfer emails** may name Cloudflare by its registrar ID, **1910**, instead of by name.

What each domain is (or was) for:
* jakerobb.dev -- my personal website.
* soleman.ski -- Squarespace site for my father-in-law's business. Never finished; dropped.
* commaspacebitch.com -- a joke domain I registered twenty years ago, never used; dropped.
* jakerobb.me, robb.online, robb.software -- just grabbed these because I could; unused.
* yourwebsiteisterrible.com -- future blog about terrible web UX and how it could be better. Maybe also grab
  yourappisterrible.com for mobile apps.

Reserved business opportunities:
* indigoapps.dev -- Indigo because it's the color Apple left out of its original rainbow logo; the idea was that I'd build apps Apple neglected. No specific ideas.
* fastodon.dev, fastodon.me - I was into Mastodon for a while and thought I wanted to build and host an ActivityPub server in Go rather than Ruby; it would be super performant, hence the name. 
* camaroev.net, camaro-ev.com, camaroev.org, camaroquestions.com, firebirdquestions.com, transamquestions.com, fbodyquestions.com, modyourcamaro.com -- I love Camaros and wanted to build something here.

## Clean up orphaned PVs

**Done (2026-09-27).** A daily CronJob,
[`../manifests/pv-janitor/`](../manifests/pv-janitor/README.md), deletes PersistentVolumes that have been Released
(their PVC deleted) for 30 days, after a 7-day warning through ntfy. Every StorageClass uses `reclaimPolicy: Retain` so
an accidental prune can't destroy data, which meant deliberately deleted PVCs left their PVs and backing storage behind
forever. The job never deletes a PV itself: it switches the PV to `reclaimPolicy: Delete`, and the provisioner that
created it removes the zvol on HexOS or the directory on the node, then the PV. That was tested on both provisioners,
and the job was tested end to end on a throwaway volume. Opt out per PV with the annotation
`homelab.jakerobb.org/pv-janitor-keep=true`; the README also covers recovering data from a Released PV.

## Compose deploy: stop restarting Telegraf on every deploy

**Done (2026-09-27).** The deploy script restarts services whose bind-mounted config changed, and Telegraf's `/:/hostfs`
mount contains every path, so any deploy that touched `docker-compose/` restarted it. The script now only considers
bind mounts under `~/docker` ([`../scripts/compose-deploy/compose-deploy.py`](../scripts/compose-deploy/compose-deploy.py)).
Tested against the live Compose config: Telegraf now matches only its own `telegraf.conf`.

## SigNoz dashboards as code, and a Temperatures dashboard

**Done (2026-09-27).** SigNoz dashboards are managed by Terraform in
[`../terraform/signoz/`](../terraform/signoz/README.md), planned on PRs and applied on merge like the other stacks. It
authenticates with an API key for the `terraform` service account (Editor role). `/api/v2/dashboards` skips Authelia so
that key can get through; SigNoz checks the key itself, and the rest of SigNoz stays behind Authelia.

The first dashboard, **Temperatures**, has one panel per kind of sensor and one line per physical host: CPU, NVMe, GPU,
memory and other components, plus fan speed and Mac throttling. To get every host onto it:

- **MS-A2:** installed Debian's `prometheus-node-exporter` on the Proxmox host, scraped by Prometheus as job
  `node-exporter`, so the usual node alerts cover it too ([`../docs/proxmox-host-metrics.md`](../docs/proxmox-host-metrics.md)).
- **rpi5-1:** its Compose Telegraf also sends its temperatures and fan speed to SigNoz over OTLP.
- **Pi control planes:** node-exporter series now carry a `node` label with the node name.
- **MacBook Pro:** was already reporting.

Lessons:
- **Service-account roles:** a new SigNoz service account can end up with no role, even when one was picked during
  creation. `GET /api/v1/service_accounts/me` shows `serviceAccountRoles: null` when that happens, and every call is 403.
- **Panel queries:** SigNoz allows one query per panel. Several data sources on one panel go inside a single
  `signoz/CompositeQuery`.
- **First apply:** a new stack's first apply is manual, because the workflow refuses to apply against empty state.

## Compose: Watchtower -> Renovate

**Done (2026-09-28).** Every image in [`../docker-compose/docker-compose.yml`](../docker-compose/docker-compose.yml)
is now pinned to the exact version that was running (found by matching each container's image digest against the
registry's tags, since `:latest`, `:stable` and untagged images don't say what they are), and Watchtower is removed.
Renovate's `docker-compose` manager (on by default in `config:recommended`) opens PRs for them like everything else;
compose-deploy's `up -d --remove-orphans` applies a merged bump and removed the Watchtower container itself.

- **Own images** (`modbus-eth-controller`, `nut-influx-relay`): their publish workflows push a `YYYYMMDD` tag on every
  push to main, which Renovate compares as a version (same as `truenas-exporter`). A second build on the same day
  overwrites that day's tag, so Renovate won't see it.
- **`edgd1er/webnut`** only publishes `latest`, so it's pinned as `latest@sha256:...` and Renovate PRs digest changes.
- **[`../renovate.json`](../renovate.json) rules:** `instantlinux/nut-upsd` gets regex versioning, because its
  `-rN` Alpine-revision suffix would otherwise pin it to one revision forever. Verified with a local
  `renovate --platform=local --dry-run=lookup`.
- **Mixed-tag images** pin the variant that was running: `eclipse-mosquitto:2.1.2-alpine`, `timberio/vector:0.58.0-debian`,
  `koush/scrypted:v0.147.0-noble-full`.
- **Image cleanup** moved to rpi5-1's crontab: `docker image prune --all --force --filter until=168h` daily at 5am,
  replacing Watchtower's `WATCHTOWER_CLEANUP`. Ofelia's own `docker-image-prune` job had been failing every day
  (`exec: "docker": executable file not found`, since `job-local` runs inside the Ofelia container, which has no Docker
  CLI), so ~12.7GB of unused images had built up. That was Ofelia's only job, so Ofelia is removed too.

## democratic-csi: pin the CSI sidecars

**Done (2026-09-28).** The chart hardcodes its CSI sidecar images and only bumps them occasionally (last in March 2025,
and then only the snapshotter), so both releases were running 2023-era attacher v4.4.0, provisioner v3.6.0 and resizer
v1.9.0. Both [`../argocd/apps/democratic-csi/application.yaml`](../argocd/apps/democratic-csi/application.yaml) and its
NFS twin now pin csi-attacher v4.13.0, csi-provisioner v6.3.0, csi-resizer v2.2.1 and csi-snapshotter v8.6.0, with
`# renovate:` comments for the existing regex manager. csi-resizer v2.3.0 had a GitHub release but wasn't on
registry.k8s.io yet; Renovate will PR it once it is.

Checked before upgrading:
- **Flags:** every flag the chart passes still exists in each new version (the resizer's `--timeout` now overrides
  its new `--resize-timeout`/`--modify-timeout`).
- **RBAC:** diffed the chart's controller ClusterRole against each sidecar's upstream `rbac.yaml`. Only the resizer
  needed more: v2.0+ watches VolumeAttributesClass once the cluster serves the v1 API (Kubernetes 1.34+), so each
  release gets a small `resizer-rbac.yaml` beside its Application. The snapshotter's missing group-snapshot rules
  only matter with its `CSIVolumeGroupSnapshot` feature gate, which is off by default.
- **Provisioner upgrade notes:** v5 turns topology on by default, but only for drivers that report
  `VOLUME_ACCESSIBILITY_CONSTRAINTS`, and democratic-csi's iSCSI/NFS drivers don't, so nothing changes; v4's
  volume-mode-conversion check only affects restores from snapshots, which aren't in use.

## Talos workload isolation (`SecurityProfileConfig`)

**Done (2026-10-01).** `workloadIsolation: true` is on all 6 nodes, rolled out one at a time after Talos v1.14.2 fixed
the CRI/sandboxd boot race (siderolabs/talos#14374). The config is
[`../talos/patches/security-profile.yaml`](../talos/patches/security-profile.yaml); the canary results, per-node
procedure and one memory-pressure gotcha are in
[`../talos/README.md`](../talos/README.md#workload-isolation-talos-114-feature-enabled-2026-10-01). democratic-csi
iSCSI and node-exporter both work under it.

## Renovate npm install breakage (`@yarnpkg/core@4.9.2`)

**Done (2026-10-02).** `npm install renovate@44.131.1+` failed with `EUNSUPPORTEDPROTOCOL` because `@yarnpkg/core@4.9.2`
depended on a yarn-only `patch:got@...` spec, which broke the "Renovate config" lint check on every PR. Fixed upstream
([renovatebot/renovate#46656](https://github.com/renovatebot/renovate/discussions/46656)); `renovate@44.132.2` installs
cleanly. The in-cluster CronJob image (`manifests/renovate/cronjob.yaml`) was bumped to 44.132.2 at the same time. Nothing
in the repo needed fixing otherwise, and no workaround pin was applied.

## Default-deny NetworkPolicies

**Done (2026-10-05).** Every app namespace is now default-deny in both directions, with a per-app allow-list built from
what each one talks to: the Gateway (Cilium's `ingress` entity), Prometheus scrapes, DNS, the API server, in-cluster
peers, LAN hosts by IP and port, and the internet minus RFC1918. Standard `NetworkPolicy` does the deny and
`CiliumNetworkPolicy` the allows, since the Gateway, API server, node IPs and LAN are Cilium entities. Hand-written apps
carry `manifests/<app>/networkpolicy.yaml`; chart-managed namespaces are in `manifests/network-policies/`. Not covered:
`hostNetwork` pods (Home Assistant, Matter Server, Scrypted, node-exporter, CSI node pods), `kube-system`, and `argocd`
(its chart's own policies). Details and the debugging recipe:
[`../argocd/README.md`](../argocd/README.md#networkpolicies-added-2026-10-05).

## Pin GitHub Actions to commit SHAs

**Done (2026-10-05).** All workflow actions are pinned to full-length commit SHAs (#165), and "Require actions to be
pinned to a full-length commit SHA" is on in Settings, Actions, General. `renovate.json` extends `helpers:pinGitHubActionDigests`, so Renovate pins any newly added tag and keeps the pins
current.

## Compose workload migration

**Done (2026-10-05).** Every workload that could leave rpi5-1's Docker Compose stack has. Each service has its own entry
above. Each is a separate ArgoCD Application behind Authelia (OIDC where the app supports it, ExternalAuth otherwise),
with persistent storage on a democratic-csi PVC, and its file in `manifests/lan-routes/` deleted when it moved. Four
containers remain on rpi5-1 on purpose:

- **`telegraf` and `vector`** stay as collectors only; both ship to SigNoz (see
  [Compose observability stack retired](#compose-observability-stack-retired)).
- **`nut-upsd`** needs USB access to the CyberPower UPS, so it stays until the hardware plan in
  [`HARDWARE.md`](HARDWARE.md) moves that Pi into the cluster. Its relay and web UI were replaced by nut-exporter.
- **`unbound`** runs in both places by design (see [`HARDWARE.md`](HARDWARE.md)); the in-cluster copy has been live since
  2026-09-29.

Config ownership was decided per service before each move: an app that rewrites its own config can't save UI changes to
a read-only ConfigMap/Secret mount, so either seed the file into the PVC once (the app owns it afterward, UI edits
survive, git isn't authoritative) or overwrite it on every start (git wins, UI edits are lost). `change-detection`,
`zwave-js-ui`, `zigbee2mqtt` and `homeassistant` all took the seed-once route (Zigbee2MQTT's and Home Assistant's config
come from the old data directory rather than a ConfigMap). Secrets go in an ExternalSecret, as env vars (Z-Wave) or a
`!secret` file (Zigbee2MQTT, whose `write()` would otherwise copy env overrides into the PVC). rpi5-1 now uses about
1.4 GB of its 16 GB, with Docker's four containers adding up to about 170 MB.

## Prometheus PVC steady-state usage

**Done (2026-10-05).** The PVC was expanded from 10Gi to 20Gi on 2026-09-30 after hitting about 85% while still growing
about 0.4 GB per 12 hours. Once the 10-day retention window filled, growth flattened: 9.1 GB on 09-30, 10.1 GB on 10-03
and 10.4 GB on 10-05 (about 48% of 20Gi, about 250k head series). That headroom is enough, so no `retentionSize` or
cardinality cut was needed.

## Renovate under the `all-branches` ruleset

**Done (2026-10-07).** The `all-branches` ruleset (matches every branch, requires signed commits) went Active on
2026-10-06. The 04:17 Renovate run on 2026-10-07 then pushed branches for PRs #192-#196 with no push rejection, and each
head commit verifies (`verified=true`; Renovate signs with its own SSH key, see the Renovate section of
[`../argocd/README.md`](../argocd/README.md)). No ruleset exclusion for `refs/heads/renovate/**` is needed.

## Proxmox config backup after the jump box swap

**Done (2026-10-07).** The first daily 03:00 backup after the swap moved rpi5-1's SSD to the new Pi landed:
`~pve-backup/backups/proxmox/proxmox-config-20261007-030001.tar.gz` sits alongside the earlier daily archives, so the
`pve-backup` user, its authorized key and the host key all carried over. See
[`../docs/proxmox-config-backup.md`](../docs/proxmox-config-backup.md).

## Old Compose data removed from rpi5-1

**Done (2026-10-08).** One week after the 2026-10-01 cutovers, the in-cluster Z-Wave JS UI, Zigbee2MQTT, matter-server,
Home Assistant and Scrypted were all Running with 0 restarts, and the nightly `homeassistant-backup` and
`scrypted-backup` Jobs had completed. Deleted `~/docker/{zwave-js-ui,zigbee2mqtt,matter-server,homeassistant,scrypted}`
on rpi5-1 (`sudo rm -rf`), which also removed the plaintext Z-Wave and Zigbee keys, the Matter fabric keys, the HomeKit
pairing identities and `core.config_entries.pre-matter-url`. The in-cluster PVCs are now the only copies. The repo-side
cleanup is in the next entry.

## Repo cleanup after the Home Assistant and Scrypted moves

**Done (2026-10-08).** Deleted `docker-compose/homeassistant/` (config, blueprints, the two SOPS-encrypted files and the
public Lutron certs), the `homeassistant/*` entries in `DECRYPTED` and `VALIDATORS` in
`scripts/compose-deploy/compose-deploy.py`, the `.gitignore` lines for Home Assistant and Scrypted, and the Home Assistant
mentions in `docker-compose/README.md` and `docs/compose-deploy.md`. The Lutron key and the NUT password now live only in the
in-cluster config, covered by the nightly `homeassistant-backup`. Two items from the original list needed no work: a failed
`homeassistant-backup` or `scrypted-backup` Job is already caught by kube-prometheus-stack's default `KubeJobFailed`
alert (default rules are on, only `kubeProxy` is off), and Bluetooth and avahi on rpi5-1 were removed in the 2026-10-06 jump
box swap. Repointing Home Assistant at in-cluster addresses is the next entry.

## Home Assistant pointed at in-cluster addresses

**Done (2026-10-08).** Home Assistant's MQTT, Z-Wave JS and Matter integrations now use the in-cluster Service names
instead of the LAN VIP hostnames. MQTT and Z-Wave were changed in the UI. The Matter integration has no reconfigure option,
so its URL was edited in `.storage/core.config_entries` on the `homeassistant-config` PVC with Home Assistant scaled to 0
(ArgoCD auto-sync paused on `root` and `homeassistant`, restored afterwards), through a throwaway busybox pod; the original is
kept as `core.config_entries.pre-matter-svc` there. The thermostat, Z-Wave and Zigbee devices all work. The VIPs themselves
come off in two days, see [`FUTURE.md`](FUTURE.md).

## Go apps: shared CI, required checks and Renovate coverage

**Done (2026-10-10).** `restock-radar`, `nut-relay`, `truenas-exporter` and `modbus-eth-controller` got the same
`ci.yml` (build, vet, test, `govulncheck` weekly and on PRs, Docker build, plus restock-radar's `ui` job) and
`docker-publish.yml` (test job gating the publish, SHA-pinned actions, a timestamp tag and the full image reference in the
run summary), all on Go 1.27.2. Their `main` branches require a PR, passing `go` and `docker` checks, signed commits and
squash merges. Renovate runs over all four from this repo's CronJob
([`../manifests/renovate/cronjob.yaml`](../manifests/renovate/cronjob.yaml)) and its commits verify, which took
`gitAuthor` set to the noreply address and `platformCommit: disabled` in each repo's `renovate.json`.

- **Unique image tags:** images are tagged `YYYYMMDDHHMMSS`, so a second publish on the same day gets a new tag. Renovate
  skipped every one of them at first, because it reads the tag as one big major version and rejects a jump over
  `maxMajorIncrement` (500). `renovate.json` sets that to 0 for `jakerobb/*` images, and the first bump PRs for all four
  appeared and merged the same day.
- **modbus's Swagger commit** goes through the `jakerobb-apps-bot` GitHub App: the Actions app can't be a ruleset bypass
  actor on a personal repository, and an app you own and install can. The ruleset is split so that signatures still
  apply to the app. See the READY.md item for the part that hasn't been exercised.
- **Pitfalls hit on the way:** `go mod tidy` removed the `go.sum` lines for the `swag` CLI and broke every modbus publish
  for about a day (the workflow now installs the binary at go.mod's version instead of `go run`); the arm64 build ran
  under QEMU and made modbus's check take five minutes (the Dockerfile cross-compiles now); and Docker Hub's 429s and
  auth timeouts failed CI (the login step uses `continue-on-error`).

## Dropped the matter-server and Z-Wave JS WebSocket VIPs

**Done (2026-10-10).** Home Assistant moved into the cluster and was repointed on 2026-10-08 to the in-cluster Service
names, so the `matter-server` and `zwave-js-ui-ws` Services went from pinned LoadBalancer VIPs (`192.168.102.133` and
`.132`, with `matter.jakerobb.org` and `zwave-ws.jakerobb.org`) to ClusterIP. The Mosquitto VIP (`.131`, `mqtt.jakerobb.org`) went the same way later that day, after five days of broker logs
showed no LAN clients. See the follow-up check in [`FUTURE.md`](FUTURE.md).
