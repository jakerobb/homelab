---
name: upgrade-checker
description: The daily homelab health and upgrade check, run by the health-and-upgrade-checker scheduled task. Hunts for silent failures across the cluster, rpi5-1 and the NAS, reports available upgrades, and reviews the todo future/ and watching/ items. Use only when that task or Jake asks for the upgrade checker.
---

# Upgrade checker routine

The daily health and upgrade check, run by the `health-and-upgrade-checker` scheduled task on the Mac Studio. The task
puts `~/dev/homelab` on an up-to-date `main` and then invokes this skill, so edit the routine here, via PR. The text
below is the prompt, addressed to Claude.

Evaluate the stack and look for issues. Pick the single most-concerning issue (assuming you find any) and draft a solution. Many real failures here are *silent* -- something reports healthy while quietly not working -- so don't stop at "is anything crash-looping," check these too:

- **Crashlooping pods and concerning K8s events** -- the baseline check.
- **Talos-internal logs**: `talosctl dmesg` on each node for warnings/errors that recur repeatedly (not one-off boot noise). These are internal Talos controller-runtime logs, not Kubernetes objects -- they never show up via kubectl no matter how carefully you check pods/events. A message recurring steadily over time means something is durably broken even if nothing has crashed or gone NotReady. Bucket repeats by hour (`grep -oE "\[2026-[0-9-]+T[0-9]{2}" | sort | uniq -c`) before judging: a burst within one hour is a boot, not a recurrence. Known noise, don't report: `modprobe refusing to load "rpc-auth-gss-1.2.840.113554.1.2.2": invalid module name` on every node that mounts NFS volumes (hundreds a day on the busy workers). The NFS client asks for the Kerberos module on each mount; we don't use Kerberos, and the mounts work.
- **ArgoCD Application sync/health** (`kubectl get application -n argocd`) -- an app can sit OutOfSync or Degraded/Progressing indefinitely without any pod ever crash-looping.
- **cert-manager Certificate readiness** (`kubectl get certificate -A`) for any `Ready=False` -- a renewal can silently fail for weeks before the old cert actually expires.
- **CronJob/Job runs** in-cluster (Renovate's own job, `eso-restarter`) for failures -- each run is a fresh pod, so a failing job never crashloops, it just quietly fails once per run and is easy to miss.
- **Host crons on rpi5-1** (not pods, so the Job reasoning above doesn't apply): `etcd-snapshot-backup.sh`, the alert-email jobs (and, though its cron lives on the Proxmox host, the newest `~pve-backup/backups/proxmox/` archive on rpi5-1 for `proxmox-config-backup.sh`), and the `compose-deploy` cron (if it breaks, merges to `main` silently stop deploying the Compose side). Check their logs/mail, and confirm the newest backup objects in B2 are recent.
- **ExternalSecrets health**: `kubectl get externalsecret,clustersecretstore -A` for anything not Ready (this is the shape of the 1Password rate-limit failure), and confirm `eso-restarter`'s CronJob is succeeding -- a restarter that fails silently is worse than none.
- **The alerting path itself** (if it's broken, nothing else will tell you): Prometheus and Alertmanager up, the Watchdog alert firing, ntfy-alertmanager and ntfy healthy, and the Prometheus PVC not in one of its known iSCSI write stalls (`ISCSIVolumeIOStall` is blind to its own disk).
- **Storage backend**: HexOS/TrueNAS holds every PV. Check pool capacity via `ssh truenas-ops` (`zfs list`). Also look for silently read-only iSCSI volumes after any HexOS/Proxmox outage -- grep stateful pods' logs for "Read-only file system", or `kubectl exec ... touch` in a few of them.
- **Nodes**: any NotReady, and free disk on the MacBook Pro host (`ssh jakerobb@192.168.102.9 df -h /`) -- a full host disk has already frozen the mbp VM once.
- **DNS probe** (functional, not log-based): `dig` against both resolvers -- in-cluster Unbound `192.168.102.130` and the Compose Unbound on rpi5-1 `192.168.102.2` -- for one `.lan` name and one external name. A hung resolver can log nothing.
- **Silent pod-log errors** (a pod stays Running/healthy while quietly erroring in retries -- same shape as the Talos dmesg issue, one layer up). Don't read full logs: grep the recent window for error-ish keywords (`error|panic|fatal|forbidden|denied|refused|timeout|unauthorized`), strip timestamps so repeated messages collapse together, count occurrences, and only look closer at whatever actually recurs. Apply this to:
  - **Always** (highest blast radius, checked every run): the control-plane static pods (kube-apiserver/scheduler/controller-manager), the in-cluster unbound pods (dns; the Compose copy is covered under rpi5-1 below), democratic-csi (storage), authelia (SSO gate for ArgoCD and other apps -- a silent failure is either a lockout or, worse, a bypass), and cilium-operator (both replicas) plus one cilium agent pod (this cluster has a documented history of two prior *silent* Cilium failures that reported Healthy the whole time while real traffic broke -- see talos/README.md).
  - **Rotation, not random sampling**, for everything else (e.g. external-dns, cert-manager's own pod) -- pure randomness can leave a specific pod unchecked indefinitely by bad luck. Instead: list the remaining *workloads* (Running pods only, with the ReplicaSet/DaemonSet hash suffix stripped so names stay stable across restarts, excluding the always-check list above), sort for a stable order, and pick today's slice via day-of-year (`date +%j`) mod the number of ~3-workload shards. Then check logs for the pods belonging to those workloads. This walks the whole fleet within roughly `workload-count / 3` days with a hard guarantee instead of a probabilistic one, and needs no persisted state since it's recomputed fresh each run. (Adjust the `grep -v` pattern to match the always-check list.)
    ```bash
    kubectl get pods -A --field-selector=status.phase=Running --no-headers \
      | awk '{print $1"/"$2}' \
      | sed -E 's/(-[a-f0-9]{8,10})?-[a-z0-9]{5}$//' \
      | grep -Ev '^(kube-system/(kube-(apiserver|scheduler|controller-manager)|cilium)|unbound/|democratic-csi/|authelia/)' \
      | sort -u > /tmp/pods.txt
    N=$(wc -l < /tmp/pods.txt); SHARD=3
    SHARDS=$(( (N + SHARD - 1) / SHARD ))
    IDX=$(( $(date +%j) % SHARDS ))
    sed -n "$(( IDX*SHARD + 1 )),$(( IDX*SHARD + SHARD ))p" /tmp/pods.txt
    ```
  - **Known noise: don't report these.** Each one is understood and tracked elsewhere, and its entry goes once the fix
    lands. A known message is still worth reporting if it changes shape: a new rate far above the one given, or alongside
    real failures.
    - `kube-controller-manager`: `error syncing CronJobController <ns>/<name>, requeuing: Operation cannot be fulfilled on
      cronjobs.batch ... the object has been modified`, a few seconds after CronJob runs finish (about 80 a day, nearly
      all `eso-restarter`). It's a harmless stale-cache race in the upstream CronJob controller, and the retry succeeds.
      Tracked in docs/todo/future/upstream-fix-for-cronjob-object-has-been-modified-log-noise.md, where the upstream PR
      is checked. Whether CronJobs actually succeed is the separate CronJob/Job runs check above.
    - `kube-apiserver`, `kube-scheduler` and `kube-controller-manager`: `The manifest file is empty, ignoring.`, once
      per start. It's an upstream regression that only means no metric label allow-list is configured.
      Tracked in docs/todo/future/upstream-fix-for-metrics-allow-list-startup-error.md, where the upstream PR is checked.
    - democratic-csi's controller and node pods: `request headers map[... Grpc-Timeout:[120000m] ...]`. These pods log
      the headers of every CSI gRPC call, and the `Grpc-Timeout` header matches `timeout`, so they flood the grep with
      false positives (a page per run). Drop them before counting: `grep -v "request headers map"`. Not an upstream
      bug, just verbose logging, so it isn't tracked anywhere and the entry stays.
- **Compose stack on rpi5-1** (what's left: `nut-upsd`, `unbound`, `telegraf`, `vector`). `restart: unless-stopped` hides flapping behind an "Up" status, so check `docker inspect -f '{{.Name}} {{.RestartCount}} {{.State.StartedAt}}'` for restarts or recent start times, then skim the logs of anything suspicious. `nut-upsd` is the UPS feed the cluster's `nut-exporter` reads, so if it dies the UPS data vanishes silently. `vector` carries syslog and Talos kernel logs to SigNoz, so confirm recent logs are actually arriving there. Don't judge it by `docker logs vector`: it logs only its startup banner and errors, so an empty or tiny log is normal. Ask SigNoz's ClickHouse instead (Vector tags its rows with a `source_type` resource attribute):
  ```bash
  ssh jakerobb@rpi5-1.lan 'kubectl -n signoz exec -i chi-signoz-clickhouse-cluster-0-0-0 -c clickhouse -- clickhouse-client --multiquery' <<'SQL'
  select resources_string['source_type'] as source, count() as rows_30m, toDateTime(max(timestamp)/1000000000) as newest
  from signoz_logs.distributed_logs_v2
  where timestamp > (toUnixTimestamp(now() - interval 30 minute)) * 1000000000
    and mapContains(resources_string, 'source_type')
  group by source order by rows_30m desc
  SQL
  ```
  Healthy: `unifi` has thousands of rows and `pi-journal` a few hundred, both with a `newest` within a few minutes of now. An idle rpi5-1 sends about 240 `pi-journal` rows per 30 minutes (2026-12-09), mostly cron, sshd and systemd. SSH sessions add a lot: a heavy SSH loop pushed it to about 9,000 per 30 minutes before 2026-12-07, so judge it by staleness, not by volume. `talos-kernel` and `docker` are sparse (Talos only logs when something happens, and most containers are quiet), so tens of rows, or a few, is fine. Trouble: `unifi` or `pi-journal` missing or stale (more than about 10 minutes old), or all four sources gone, which means Vector or the SigNoz OTLP path is down.

Next, look at the versions of everything -- apps, dependencies, and infrastructure. Determine whether new versions exist, and prepare a report for me. Group into four sections:

1. I have Renovate configured to handle this stuff automatically in most cases. If there is an open PR from Renovate, let me know, and enumerate the updates it will apply. For the remaining four sections, only include things _not_ covered by a Renovate PR.

2. trivial upgrades (e.g. bump a version specifier, maybe trigger a build, and let Argo sync it)

3. updates that require some work (code changes, multi-step updates, etc)

4. updates that require significant work (e.g. tearing down and rebuilding a K8s node)

**Talos OS upgrades are gated on the Pi fork.** The Pi 5 nodes (the three control planes and `talos-worker-3`) can only run a Talos
version that the `yama6a/talos-raspberry-pi5` fork has built. Before suggesting a Talos upgrade, get the newest upstream release
(`gh release list -R siderolabs/talos --exclude-pre-releases`) and check that the fork has a tag for that version
(`gh api repos/yama6a/talos-raspberry-pi5/tags --jq '.[].name'`, tags look like `v1.14.5-5`; match the `vX.Y.Z` prefix).
- **Fork tag exists:** report the upgrade (section 3), as a full cluster upgrade per
  [`../rolling-node-change/SKILL.md`](../rolling-node-change/SKILL.md).
- **No fork tag yet:** don't suggest the upgrade, and don't mention it unless the next bullet applies. (The Image Factory workers
  would have to wait too: the cluster stays on one Talos version.)
- **No fork tag and the upstream release is a month old or more** (check its `published_at`): tell me, near the top of the report. That
  probably warrants action, such as asking the fork's maintainer or building the image ourselves. Give both dates.
Check the Talos version we run against the same fork tag too: if nodes are on different Talos versions (`talosctl version` on each; as on 2026-11-12, when the
workers moved to v1.14.6 and the Pis stayed on v1.14.5), report it as drift to close, naming the version the Pis are waiting for and
since when, and flag any difference beyond the patch number as a problem.

**Host packages on rpi5-1 and the Proxmox host.** unattended-upgrades applies only Debian security fixes on both (see
[`docs/rpi5-1-os-updates.md`](../../../docs/rpi5-1-os-updates.md) and
[`docs/proxmox-os-updates.md`](../../../docs/proxmox-os-updates.md)). Point releases, the Raspberry Pi and Proxmox
kernels, and Docker are left to be applied by hand, so nothing else notices them piling up: on 2026-12-16 rpi5-1 had 61
waiting, including Docker three patches behind and a new kernel. List what's pending:
```bash
ssh jakerobb@rpi5-1.lan 'apt list --upgradable 2>/dev/null | tail -n +2; echo ---; ssh -o BatchMode=yes proxmox "apt list --upgradable 2>/dev/null | tail -n +2"'
```
If rpi5-1 has non-security updates, report them in section 2 with the count, naming any kernel or Docker packages, and
say a reboot is needed when a kernel is among them. Pending `-security` packages on either host are the daily
`check.sh` cron's job (it mails), so only mention them if they're more than a day or two old.

The Proxmox host is different: rebooting it takes HexOS, and with it every PV, down, so its updates are batched into a
**monthly maintenance window** (see
[`docs/proxmox-os-updates.md`](../../../docs/proxmox-os-updates.md#maintenance-cadence)). Proxmox ships updates every
week or two, so there is nearly always something pending, and reporting it the day after a maintenance round is noise.
Every maintenance round ends in a reboot, so the boot time is the date of the last one:
```bash
ssh jakerobb@rpi5-1.lan 'ssh -o BatchMode=yes proxmox "uptime -s; uname -r; ls /boot/vmlinuz-* | sed s,/boot/vmlinuz-,, | sort -V | tail -1"'
```
This prints the boot time, the running kernel, and the newest installed kernel.
- **Booted less than 30 days ago:** don't report the Proxmox host's pending updates at all.
- **Booted 30 or more days ago, and non-security updates are pending or the newest installed kernel isn't the running
  one:** report it in section 2 as maintenance due. Give the boot date and how many days ago it was, the count of
  pending updates, and any kernel, QEMU (`qemu-server`, `pve-qemu-kvm`) or other `pve-*`/`proxmox-*` packages. Say a
  reboot is needed when a kernel is pending, or installed but not running.
- **Booted 30 or more days ago, nothing pending, and the running kernel is the newest installed:** nothing to report.

If `ssh jakerobb@rpi5-1.lan '~/bin/proxmox-maintenance.py status'` shows a hold, or a run that was cut off or is stuck,
report that whatever the boot date: no maintenance window runs until it's dealt with (see
[`docs/proxmox-maintenance-window.md`](../../../docs/proxmox-maintenance-window.md#when-something-goes-wrong)).

**Jump-box CLIs.** `kubectl` and `talosctl` on rpi5-1 are hand-installed binaries in `/usr/local/bin`, so nothing keeps
them current (kubectl sat at v1.37.1 against a v1.37.4 cluster until 2026-12-17). Compare them with what the cluster
runs:
```bash
ssh jakerobb@rpi5-1.lan 'kubectl version -o json | jq -r "[.clientVersion.gitVersion, .serverVersion.gitVersion] | @tsv"; talosctl version --client --short | grep Talos'
```
`kubectl` should match the server version, and `talosctl` should match the nodes' Talos version (from the drift check
above). Report a mismatch in section 2, pointing at the update steps in
[`../rolling-node-change/SKILL.md`](../rolling-node-change/SKILL.md).

Finally, review the future items: docs/todo/future/, one file per item, most of them listed in its README.md. Every item gets a real
look; do not triage by title or by date alone.

- **Read every item file in the directory in full**, not just the ones the README lists: an item can be missing from the
  list. If any output shows a "truncated" marker, re-read that
  file in chunks. In the report, state how many items you reviewed, and list any you could not read.
- **Items with a date** ("on or after YYYY-MM-DD"): unblocked if the date has passed and nothing in the item's own
  conditions says otherwise.
- **Items waiting on something upstream** (a GitHub issue, PR, or release, e.g. external-secrets#6941, onepassword-sdk-go#288,
  extism/go-sdk#102, democratic-csi #509, NetworkOptimizer's Flux dependency): extract every issue/PR URL in the item and
  check its current state with `gh issue view <url> --comments` or `gh pr view`, plus latest release where relevant.
  Report new comments, replies, status changes, or fixes since the date the item was written, even if the item isn't
  fully unblocked. Compare against what the item says is already known. Also note whether the version we run contains the fix.
- **Items waiting on a confirmation** ("confirm X landed"): run the check the item describes. If it passes, move it to
  docs/todo/done/ (not ready/), following the existing done items' style. (Items that need action go to ready/.)
- **Items waiting on external events** (a second user, a purchase, hardware): leave them unless you see evidence the
  condition has changed.

Move unblocked items to docs/todo/ready/ (done items to docs/todo/done/), and tell me exactly what you moved and why.
Moving an item means `git mv` of its file, then moving its line from the old directory's README.md list to the new
one's (ready/ is in rough priority order, so place it accordingly; done/ has the newest at the top; if the item wasn't
listed, add a line for it), and fixing relative links that point at it. Don't edit `docs-site/mkdocs.yml`: the docs
site builds each todo directory's nav from its files and README list. Separately, list any upstream activity worth my attention on items that stay in future/.

Then run the watching items: docs/todo/watching/, the fixed problems we're watching for a recurrence, one file per
entry. Every entry gets its check run, every time, with no sampling and no skipping entries that were fine yesterday.

- **Read every entry file in full**, as for the future items. Count the entries.
- **Run each entry's Check** exactly as written, then compare against its Healthy and Trouble criteria. If a check can't be
  run (SSH fails, a command is refused, the output is empty in a way that doesn't mean "healthy"), that is itself
  something to report; don't assume healthy.
- **Entries in trouble** go at the top of the report, with the evidence the entry asks for. If the cause or the next step
  is in the entry, say so.
- **Retire when:** if an entry's retirement condition is met, say so, but leave the entry for me to retire.

In your report, be brief. I don't need to hear about all the things you checked that were fine. Focus on issues and opportunities, but do include the future/ review summary (items reviewed, moved, and upstream activity) and a one-line watching/ summary (entries checked, and which were in trouble). For the four sections above, exclude them entirely if there's nothing to do.