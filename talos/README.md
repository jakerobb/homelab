# Talos cluster config

## Current state

_(as of 2026-12-27)_

- **Talos v1.15.0** (kernel 7.3.10) on all seven nodes. The four Pi 5 nodes (3 control planes and `talos-worker-3`)
  run fork `v1.15.0-5` (`v1.14.8-3` was the first build past v1.14.5 that boots them; see "Pi 5: fork v1.14.7-1 breaks
  boot"). Its images default to PCIe Gen3, so the Pis' NVMe links run at 8.0 GT/s; Gen3 isn't officially supported on the Pi 5, so
  suspect it first if PCIe or NVMe errors appear. **Kubernetes v1.37.4**.
  Upgrade procedure: [`../.claude/skills/rolling-node-change/SKILL.md`](../.claude/skills/rolling-node-change/SKILL.md).
- 3-node control plane on Raspberry Pi 5 (4GB), already installed and working.
  Control planes use a **custom installer image**, `ghcr.io/yama6a/talos-raspberry-pi5:v1.15.0-5` plus the `hive` U-Boot,
  since stock Talos doesn't support the Pi5 directly (no NVMe-capable U-Boot in the official
  `rpi_5` overlay — see [siderolabs/sbc-raspberrypi#96](https://github.com/siderolabs/sbc-raspberrypi/issues/96)).
  `yama6a/talos-raspberry-pi5` is a maintained downstream that reuses the
  same `talos-rpi5/sbc-raspberrypi5` overlay and `talos-rpi5/u-boot` fork for the actual NVMe-boot
  fix (credited, not reinvented) while tracking current Talos releases itself — see its own
  [FUTURE_WORK.md](https://github.com/yama6a/talos-raspberry-pi5/blob/main/FUTURE_WORK.md): the
  goal is to retire itself once that U-Boot patch lands upstream.
  **`v1.15.0-5`'s plain tag is not what's actually running on these 3 nodes** — it still ships a
  `u-boot.bin` without the EFI-variable fix (checked 2026-12-27), so it's only safe as a *version/architecture reference*, never as a real `talosctl
  upgrade --image` target. See "Pi 5 U-Boot fix"
  and "Machine-config install.image" below before touching any control-plane install image.
  **Any amd64 worker (e.g. the MS-A2 Talos VM) must use a Factory schematic image
  (`factory.talos.dev/installer/<schematic-id>:<version>`) — `ghcr.io/siderolabs/installer` doesn't
  exist for recent releases, and the rpi5 installer image must never be reused for amd64 hardware.**
  Currently `factory.talos.dev/installer/85824046c9070c5b1dbcd4c6673157d7cd6d78785c10c3dc03a1b0f2a50c1615:v1.15.0`
  (on v1.15.0 now; the `iscsi-tools` + `util-linux-tools` schematic, plus the kernel-log arg — see "iscsi-tools extension" and
  "Talos kernel logs" below), confirmed against both workers' live `get extensions` output and persisted in machine
  config as of 2026-10-05. (Before that: `613e1592…`, the same extensions without the kernel arg.)
- CNI: Cilium — version tracked in
  [`../argocd/apps/cilium/application.yaml`](../argocd/apps/cilium/application.yaml)'s
  `targetRevision` (see "Cilium: version management" below for how upgrades work), with
  `kubeProxyReplacement` enabled, full eBPF host routing
  (`bpf.masquerade: true`, `Host: BPF` — not the `Legacy`/iptables fallback),
  and **L2 announcements** for LoadBalancer IPs (see `cilium/values.yaml`).
- LoadBalancer IP pool: `192.168.102.128/26` (`.128-.191`), announced via
  `cilium/l2-announcement-policy.yaml` — the pool just responds to ARP
  directly, so it looks like a normal host on the LAN to everything else. Only
  non-control-plane nodes announce (via `node-role.kubernetes.io/control-plane
  DoesNotExist`, not a manual label — new workers need no extra labeling to
  participate). Exception: Services labeled `homelab.jakerobb.org/l2-announce: nic-10g`
  are announced only by 10GbE workers, via
  `cilium/l2-announcement-policy-10g.yaml` (see "Node NIC-speed labels"
  below). Like the main policy, it's applied by hand with `kubectl apply`,
  not by ArgoCD.

### Why L2 announcements instead of BGP

BGP was the original design (peering Cilium with the UCG Fiber, `localASN
65001` / UCG `65000`) and mostly worked — sessions established, routes
exchanged correctly — but external LoadBalancer traffic was **broken the
entire time** (confirmed on a service that had been "up" for 67 days with
this bug the whole time; BGP was configured but never actually validated
end-to-end until 2026-09-13). Symptom: TCP handshake completed, then zero
data ever flowed in either direction afterward. A synchronized packet capture
(client, both worker nodes, `cilium monitor`) showed the true pattern: only
the *first* packet of a new flow toward the LB IP got through in each
direction — every packet after that, client→server, silently vanished, while
the server kept retransmitting its SYN-ACK. That's the signature of a
router-side flow-acceleration/fast-path bug (caches the first packet's
forwarding decision, then the cached decision goes stale for the rest of the
flow) — not anything on the Cilium/Talos side. Ruled out, with actual
evidence, before concluding this: BGP session state, FRR config correctness,
ECMP path count (tested both `maximum-paths 3` and `1`), control-plane nodes
participating as peers, Cilium's `Legacy` vs `BPF` host-routing mode, and BPF
masquerade — none of it moved the needle. No fix found in Ubiquiti's or
Cilium's community trackers for this specific pattern on the UCG Fiber, so we
pivoted to L2 announcements, which avoids router-side dynamic routing
entirely. The UCG's BGP peering config (uploaded via Policy Engine > Dynamic
Routing) should be removed there since nothing uses it anymore.

## Where the secrets actually live

The Talos secrets bundle (`secrets.yaml`), the rendered `controlplane.yaml` /
`worker.yaml` machine configs, and `talosconfig` all live on the jump box
**rpi5-1.lan** (`192.168.102.2`, user `jakerobb`) at `~/talos/homelab`. `talosctl`
itself is also installed there. Treat that host as read-only unless a change is
explicitly requested.

These files are **intentionally not committed here** — `controlplane.yaml` /
`worker.yaml` embed real key material (cluster CA, join tokens), not just config.
The `.gitignore` blocks them by filename as a safety net.

## Secrets: SOPS + age (decided 2026-09-08)

The Talos secrets bundle is committed here as `secrets.sops.yaml`, encrypted with
[SOPS](https://github.com/getsops/sops) using an [age](https://github.com/FiloSottile/age)
key (rule in `.sops.yaml` at repo root). This repo is now self-contained for the
secrets bundle — no more hard dependency on rpi5-1 surviving.

- **Age public key:** `age1nqvgqc45f5j9y9ch0lyccdefeazs26xkp732rujp23nqeqmdjefshruqs8`
- **Age private key:** lives at `~/.config/sops/age/keys.txt` on Jake's Mac, and is
  also duplicated in 1Password for durability. Optionally also worth putting in a
  `SOPS_AGE_KEY` GitHub Actions repo secret once a self-hosted runner exists, so CI
  can decrypt too.
- To decrypt/use: `export SOPS_AGE_KEY_FILE=~/.config/sops/age/keys.txt` then
  `sops --decrypt talos/secrets.sops.yaml`.

**Scope note:** this brings the *secrets bundle* into the repo; the rendered
per-node machine configs (`controlplane.yaml`/`worker.yaml`) are still
generated directly with `talosctl` on demand (using this decrypted secrets
bundle) rather than committed — see "Talos config: fully reproducible from
committed inputs" below for the exact, now-verified command and why that's
safe. Still not using [Talhelper](https://github.com/budimanjojo/talhelper)'s
declarative `talconfig.yaml` — with every setting in the rendered config now
accounted for by a committed patch (same section below), there's no remaining
correctness reason to adopt it; it'd be a workflow-ergonomics change at this
point, not a reproducibility one.

## Talos config: fully reproducible from committed inputs (2026-09-22)

Confirmed and closed the gap the "Scope note" above used to flag: every
non-secret setting in the live `controlplane.yaml`/`worker.yaml` on rpi5-1
is now accounted for by a committed patch, and a fresh render from
`secrets.sops.yaml` + `talosctl gen config` + `talos/patches/*` reproduces
the live files exactly (modulo node identity and a couple of harmless,
explicitly-noted quirks below). `rpi5-1`'s copies are no longer the only
record of how this cluster is actually configured — they're a regenerable
build artifact again.

**Method** (redoing this after a future config change, or just re-verifying):

1. On rpi5-1, render a patch-free baseline from the real secrets bundle,
   reusing its CA/tokens rather than generating new ones:
   ```bash
   cd ~/talos/homelab
   talosctl gen config homelab https://192.168.102.11:6443 \
     --with-secrets secrets.yaml \
     --install-disk /dev/nvme0n1 \
     --install-image ghcr.io/talos-rpi5/installer:v1.11.5 \
     --additional-sans 192.168.102.11,192.168.102.12,192.168.102.13 \
     --kubernetes-version 1.37.1 \
     --talos-version v1.11 \
     --output-dir /tmp/gen-config-diff
   ```
   `--talos-version v1.11` matters: without it, current `talosctl` (v1.14.1)
   emits the newer multi-document config format (settings like KubePrism,
   the kubelet config, and pod/service subnets split into their own
   `apiVersion: v1alpha1 / kind: Kube*Config` documents) instead of the
   single legacy `v1alpha1 Config` document this cluster was originally
   bootstrapped with and that `talosctl patch machineconfig` targets —
   comparing the two formats directly produces spurious diffs on
   every field, not real gaps. Pin `--kubernetes-version` to the cluster's
   actual running version (`kubectl get nodes`) too, or every component
   image tag (`kube-apiserver`, `kubelet`, etc.) shows as a false diff.
   The cluster name/endpoint/disk/image flags above are the original
   bootstrap invocation (recovered from rpi5-1's shell history) — don't
   guess at them from scratch.
2. Apply every committed patch (all of `talos/patches/control-plane/*.yaml`
   except the per-node hostname patches `cp1.yaml`/`cp2.yaml`/`cp3.yaml`,
   plus `talos/patches/discovery-registry-fix.yaml`,
   `talos/patches/kubelet-log-limits.yaml`,
   `talos/patches/kubelet-parallel-image-pulls.yaml` and
   `talos/patches/nameservers.yaml`, for `controlplane.yaml`;
   just the two `kubelet-*.yaml` patches, `nameservers.yaml` and `iscsi-max-sectors.yaml` (appended 2026-10-12) for
   `worker.yaml` — the per-worker hostname
   *and* iSCSI kernel-module/extraMounts patches
   (`talos/patches/workers/worker-{1,2}.yaml`) are deliberately per-node,
   same as the control-plane hostname patches, and not folded into the
   shared template) with `talosctl machineconfig patch <base> -p @<patch>
   ... -o <out>` (offline, no cluster access needed).
3. Diff **structurally** (parsed YAML, not text) against each live node's
   actual machine config — pull that directly from the node rather than
   trusting the on-disk file, since it can drift (see below):
   `talosctl -e <ip> -n <ip> get machineconfig -o yaml`, extract `.spec`.
   Redact anything secret-shaped (keys, certs, tokens, long base64/PEM
   blobs) before ever printing a diff — several fields here (`certSANs`,
   the discovery `clusterSecret`, etc.) are real key material.

**What this found:** one real, previously-undocumented gap —
`cluster.network.cni.name: none` and `cluster.proxy.disabled: true` were
live on all 3 control planes (Cilium fully replaces both Flannel and
kube-proxy — see "Ingress: Gateway API" and the Cilium values below) but
existed in no committed patch anywhere. Added
[`talos/patches/control-plane/disable-flannel-kubeproxy.yaml`](patches/control-plane/disable-flannel-kubeproxy.yaml)
to close it. Verified as a true no-op before trusting it: `talosctl patch
machineconfig` reported **"Apply was skipped: no changes detected"** on
all 3 control planes (cp1, then cp2, then cp3, checking `kubectl get
nodes` stayed `Ready` and the VIP stayed reachable after each) — not just
"didn't break anything," but confirmation the live setting and the new
patch are byte-identical. Everything else the original investigation
flagged (KubePrism, `disableManifestsDirectory`, pod/service subnets, the
base kubelet config, the disk selector) turned out to already be either a
`talosctl` v1.14.1 default or covered by an existing patch — genuinely
nothing else to add.

**Also found and fixed:** the on-disk `controlplane.yaml`/`worker.yaml`
templates on rpi5-1 had themselves drifted from what several existing
patches (`vip.yaml` in particular — the whole `machine.network` block was
missing) claimed to have been folded into them, most likely from a plain
`talosctl gen config` re-run during the 2026-09-21 install-image-drift
investigation above that overwrote the manually-patched copies. They also
carried a dead `machine.nodeLabels.bgp-speaker: true` — a leftover from
the abandoned BGP approach (see "Why L2 announcements instead of BGP")
that was never actually applied to any live node (confirmed via each
node's real `machineconfig`). Regenerated both files via the method above
(baseline + every non-per-node patch) and replaced the on-disk copies;
backups of the pre-regeneration files are at
`~/talos/backup-2026-09-22/*.bak` on rpi5-1. Per-node hostnames and the
worker iSCSI settings are intentionally *not* in these shared templates —
apply `cp{1,2,3}.yaml` / `worker-{1,2}.yaml` on top when actually
provisioning a specific node, matching how they're applied live today.

**Known, harmless residual diffs** (don't re-investigate these — traced to
their root cause already, both cosmetic):
- **cp1** carries an explicit `cluster.discovery.registries.service.disabled:
  false` where a from-scratch render omits the key (same effective value,
  Talos's default) — cp1 never got `discovery-registry-fix.yaml` applied
  (it didn't need the `kubernetes` half of the fix — see "Kubernetes
  discovery registry" above), so it never picked up the redundant explicit
  `service.disabled: false` either.
- **cp2/cp3** have one fewer duplicate `192.168.102.11` entry in
  `apiServer.certSANs` than a fresh render produces — harmless (duplicate
  SAN entries don't affect TLS validity either way), just an artifact of
  exactly how cp1's original bootstrap `--additional-sans` differed from
  whatever regenerated cp2/cp3's config later.
- **Workers':** `machine.install.image` still (correctly) differs — see
  "Machine-config install.image" above for why that field is
  deliberately never persisted to a committed patch for either node type.

## Ingress: Gateway API (decided and deployed 2026-09-13)

Using [Gateway API](https://gateway-api.sigs.k8s.io/) instead of a classic
`Ingress`/ingress-nginx-style controller — `kubernetes/ingress-nginx` is
headed for retirement (maintenance mode now, targeted retirement ~early
2026) with Gateway API as the sanctioned successor, and Cilium already ships
its own Gateway API implementation (embedded Envoy) so it's a Helm flag, not
a second controller/data-plane to operate. The Gateway's LoadBalancer Service
reuses the existing LB pool and L2 announcement policy exactly like any other
`Service` — confirmed working (`curl` to the Gateway IP gets a real `404` from
`server: envoy`, not a connection failure).

**CRDs: experimental channel, not standard** — Cilium 1.19.5's operator hard
-requires the `TLSRoute` CRD to serve `gateway.networking.k8s.io/v1alpha2`
(`failed to setup field indexer... no matches for kind "TLSRoute" in version
"v1alpha2"`, fatal at startup). The *standard* channel's `TLSRoute` CRD no
longer serves that version; only the *experimental* channel does — even
though we're not using TLSRoute today. So:
```
kubectl apply -f https://github.com/kubernetes-sigs/gateway-api/releases/download/v1.6.2/experimental-install.yaml
```
Two gotchas applying that one file:
- It's large enough that plain `kubectl apply` blows the
  `last-applied-configuration` annotation's size limit on `BackendTLSPolicy`
  — use `kubectl apply --server-side --force-conflicts` instead.
- The bundle ships its own `safe-upgrades` `ValidatingAdmissionPolicy`, which
  **blocks switching an existing CRD from standard to experimental channel**
  — and since that policy is itself one of the objects in the file, applying
  the whole file in one shot recreates the policy partway through and then
  blocks the rest of the same apply. Fix: apply everything **except** the
  `ValidatingAdmissionPolicy`/`ValidatingAdmissionPolicyBinding` docs first
  (gets every CRD switched to experimental), then apply the full file again
  (now a no-op for the CRDs, restores the safe-upgrades policy for next time).

Apply order after that:

1. CRDs above, before touching Cilium — the operator needs them present at
   startup.
2. `helm upgrade cilium cilium/cilium --version <currently-deployed chart
   version> -n kube-system -f cilium/values.yaml` (as `cilium-values.yaml` on
   rpi5-1 — check `helm list -n kube-system` for the version actually
   running rather than assuming latest; this change didn't bump the chart).
   Cilium's operator then auto-creates the `cilium` GatewayClass — it isn't
   committed here.
3. **Restart, don't just wait** — same failure mode as the `bpf.masquerade`
   rollout: `enable-envoy-config` isn't hot-reloaded, so both `cilium-operator`
   and the `cilium` agent DaemonSet keep running with the old value until
   restarted. Symptoms if you skip this: `cilium-operator` crashloops with
   the TLSRoute error above until it picks up the CRDs on a restart, and even
   after that, `GatewayClass`/`Gateway` show `Accepted`/`Programmed: True`
   but requests get TCP `RST` (`service-no-backend-response: reject`, since
   the agent never actually started Envoy) — check agent logs for `module=
   agent.controlplane.config-drift-checker key=enable-envoy-config
   actual=false` to confirm.  `kubectl -n kube-system rollout restart
   deployment/cilium-operator` then `rollout restart ds/cilium`, verifying
   pods come back healthy after each before moving on.
4. `kubectl apply -f cilium/gateway.yaml` — creates the `gateway-system`
   namespace and a `Gateway` with a plain HTTP (port 80) listener open to
   `HTTPRoute`s from any namespace.

**Deliberately deferred:** TLS/443 (needs cert-manager or a manual cert, plus
a decision on an internal CA vs public DNS-01), and any actual `HTTPRoute`s
— those get added per-app in that app's own namespace as apps move onto the
cluster. ArgoCD's own UI is the likely first one.

**Gotcha found and fixed (2026-09-15):** `argocd.jakerobb.org` stopped
resolving to a working connection from the LAN — DNS was correct, and the
Gateway/Envoy/Authelia chain was confirmed healthy from *inside* the cluster
(`curl` to the Service ClusterIP worked fine), but nothing outside the
cluster could reach the LB IP at all. Root cause, confirmed via `tcpdump`:
`cilium/l2-announcement-policy.yaml` hardcoded `interfaces: [^eth0$]`, but
the MS-A2 Talos worker VMs' real NIC is `ens18` (standard Proxmox
virtio-net naming) — nothing ever matched, so Cilium's L2 responder held the
leader lease and reported "Running" while silently never answering ARP for
the LB IP. No evidence this ever worked correctly for the current worker
VMs; it likely only looked validated because the original "confirmed
working" `curl` test after the initial Gateway API cutover was against the
Service directly, not tested via the external LB IP from the LAN. Fixed by
removing the `interfaces` restriction entirely — an omitted `interfaces`
field announces over all of a node's interfaces (Cilium's documented
default), which is also more robust than hardcoding a NIC name given future
physical workers may use yet another naming scheme. Same "not hot-reloaded"
gotcha as `enable-envoy-config` above: applying the policy change alone
wasn't enough, needed `kubectl -n kube-system rollout restart ds/cilium`
before the L2 responder actually picked it up.

## Cilium: version management

Cilium's ongoing lifecycle is an ArgoCD `Application` —
[`argocd/apps/cilium/application.yaml`](../argocd/apps/cilium/application.yaml) —
sourcing the chart from `helm.cilium.io` with values coming from this same
`cilium/values.yaml` (via a multi-source `$values` ref, so there's one copy
of the config either way). **Never run a manual `helm upgrade cilium`** —
bump `targetRevision` and/or edit `cilium/values.yaml`, then Sync from
ArgoCD.

Deliberately **manual sync policy** (no `automated:` block), unlike every
other app under `argocd/apps/` — the only app where that's true. Cilium is
the CNI: a bad auto-sync has cluster-wide blast radius (breaks networking
for every pod, including ArgoCD's own, leaving nothing able to auto-revert
it), and this cluster has had two *silent* Cilium failures (the BGP outage
and the L2-announcement interface regex bug, both above) where the
DaemonSet reported `Running`/Healthy the whole time traffic was actually
broken — exactly what ArgoCD's resource-status health checks would also
have missed. Treat syncing as a conscious, one-at-a-time action: Sync, then
run [`cilium/validate.sh`](cilium/validate.sh) from rpi5-1 (or anywhere on
the LAN) before trusting it (the daily upgrade checker does both for Renovate's patch
releases, and rolls back if it fails; see "Reviewed merges" in
[`../argocd/README.md`](../argocd/README.md#renovate-dependency-updates-decided-and-deployed-2026-09-16)) — it curls every LoadBalancer IP and HTTPRoute
hostname from outside the cluster and checks each agent's actual datapath
mode, instead of just asking Kubernetes whether the pods are Ready.

**Before bumping `targetRevision` to a new minor version:** diff the
chart's default `values.yaml` between the current and target versions first
— catches upstream schema changes that might silently affect something
`cilium/values.yaml` actually sets, before they land live. Also worth
running the official `cilium-preflight` release first on Pi-class hardware,
so image pulls happen ahead of the real rollout rather than during it — one
gotcha: `helm install cilium-preflight ... --set preflight.enabled=true`
fails with an ownership conflict on the auto-created `GatewayClass`
(`cilium-preflight` can't own a resource the real `cilium` release already
owns) unless you also pass `--set gatewayAPI.enabled=false` for the
preflight release specifically — the preflight DaemonSet doesn't need
Gateway API to pre-pull images anyway. The one-time `upgradeCompatibility: "1.19"`
flag from the 1.19→1.20 migration was removed on 2026-10-16, which lets
`envoy-xds-mode` take 1.20+'s default of `"ads"`.

Cilium was originally adopted into ArgoCD from resources that already
existed from earlier manual `helm upgrade` CLI runs, not created by Argo —
the first Sync just relabels them under Argo's tracking (Argo's Helm source
renders and applies manifests directly; it doesn't drive the `helm` CLI or
touch a release object). That left an old, plain `cilium` Helm release
object stale/orphaned in `kube-system` — harmless to ignore, nothing reads
it going forward, but worth knowing about if it's ever noticed and looks
alarming.

## Hubble relay, UI and CLI (added 2026-09-29)

Hubble runs inside every Cilium agent (on by default). On top of that,
[`cilium/values.yaml`](cilium/values.yaml) enables `hubble-relay`, which
joins all nodes' flows into one stream, and Hubble UI at
<https://hubble.jakerobb.org> (behind Authelia; route in
[`../argocd/apps/cilium/httproute-hubble-ui.yaml`](../argocd/apps/cilium/httproute-hubble-ui.yaml)).
The `hubble` CLI is on rpi5-1 in `/usr/local/bin`, installed by hand from
[cilium/hubble releases](https://github.com/cilium/hubble/releases) with its
`.sha256sum` checked. Useful commands:

- `hubble observe -P --verdict DROPPED -f`: follow dropped packets and why.
- `hubble observe -P -n <namespace> --last 50`: recent flows for one app.
- `hubble status -P`: relay health. "Connected Nodes" should equal the node
  count; [`cilium/validate.sh`](cilium/validate.sh) checks this.

**Certificates come from cert-manager**, not the chart
(`hubble.tls.auto.method: certmanager`). The chart's default `helm` method
generates a fresh random CA on every render under ArgoCD, since its
`lookup` of the existing CA Secret returns nothing there. The relay's client
cert and the agents' server cert could then be signed by different CAs, and
the relay would fail to connect with every pod still Running. The CA and
Issuer live in
[`../manifests/cert-manager-config/hubble-ca.yaml`](../manifests/cert-manager-config/hubble-ca.yaml).

**First sync after this change: enable Prune.** The chart no longer renders
the `cilium-ca` and `hubble-server-certs` Secrets, so ArgoCD lists them for
pruning. Pruning `hubble-server-certs` is safe: cert-manager rewrites it from
its new Certificate within seconds, the agents mount it as an optional volume
and reload it without restarting, and it only affects Hubble, not the
datapath. Nothing else in this cluster uses `cilium-ca` (no ClusterMesh).
The agent DaemonSet and `cilium-config` render identically before and after
this change, so the sync doesn't restart any agent.

## Pi 5 U-Boot fix

The stock Raspberry Pi 5 U-Boot doesn't advertise EFI `SetVariable` support at runtime, so Linux mounts
`/sys/firmware/efi/efivars` read-only. systemd-boot's boot-entry bookkeeping is entirely EFI-variable-based on this
platform, so any `talosctl upgrade` that has to point the bootloader at a new UKI fails at the bootloader step:

```
updating EFI variables
failed to install bootloader: failed to create efivarfs reader/writer: invalid argument
```

The attempt fails cleanly before any reboot, so a failed attempt leaves the node as it was. This is a different U-Boot
problem from the NVMe/PCIe one the `yama6a/talos-raspberry-pi5` fork exists to fix, and the fork's builds don't carry a
fix for it.

**The fix:** [excavador/u-boot-rpi5](https://github.com/excavador/u-boot-rpi5/releases/tag/v2025.04-rpi5-3-hive.2),
`hive` branch, built with `CONFIG_EFI_RT_VOLATILE_STORE`. It ships as a bare `u-boot.bin`:

```bash
curl -fsSLO https://github.com/excavador/u-boot-rpi5/releases/download/v2025.04-rpi5-3-hive.2/u-boot.bin
curl -fsSLO https://github.com/excavador/u-boot-rpi5/releases/download/v2025.04-rpi5-3-hive.2/SHA256SUMS
sha256sum -c SHA256SUMS   # 9aa3c44ab42d181dd3ecf1aa2759f2ee702e019d590110fd41c4a415de311265  u-boot.bin
```

All 3 control planes run the patched firmware. `talos-worker-3` runs the stock U-Boot 2026.10 from fork `v1.15.0-5`,
and doesn't need the patch: it boots through GRUB, which uses no EFI variables (see "ESP size"). The 3 amd64 workers are
unaffected (standard UEFI via Proxmox/OVMF, or QEMU's own on the MBP). **The patch is still needed for every future Talos
bump of a control plane:** the fork's plain tag still ships a `u-boot.bin` without the fix (`v1.15.0-5`'s is
byte-identical to `v1.14.8-3`'s U-Boot 2026.10, checked 2026-12-27), and its overlay install step re-copies
whatever is embedded in the image doing the install, silently reverting the fix. Before assuming a plain upgrade works,
check whether the fork (or upstream `siderolabs/sbc-raspberrypi`) has merged the `hive` fix. Until it has, always build
the combined image below for the control planes.

### Where U-Boot lives

A plain file, `/boot/EFI/u-boot.bin`, on the same FAT32 ESP as `config.txt`, the DTB/overlays, systemd-boot and the
Talos UKI. It isn't on a separate SPI/EEPROM chip. Talos's `rpi_5` overlay installer
(`siderolabs/sbc-raspberrypi`, `installers/rpi_5/src/main.go`) copies the image's
`overlay/artifacts/arm64/u-boot/rpi5/u-boot.bin` to `/boot/EFI/u-boot.bin` on **every** install and upgrade.

### Patching a node that still has the unfixed firmware

Only needed for a Pi node whose disk was written from a stock image. `machined` doesn't care what's inside the image
passed to `talosctl upgrade --image`; it execs the literal path `/bin/installer` and checks the exit code. So a minimal
container whose `/bin/installer` mounts the ESP and copies `u-boot.bin` over directly (no EFI variable involved) can
fix the firmware remotely. The runnable scripts, including a read-only dry-run variant, are in
[`tools/uboot-fix/`](tools/uboot-fix/); update `NEW_HASH` and `BACKUP_NAME` there first and read its `README.md`.

- **Dry-run first** against the real node. It mounts read-only and deliberately exits 1, so no reboot happens and the
  node is untouched, and it confirms partition detection before a write matters.
- The script verifies the staged payload's hash before touching the original, keeps a backup of the original on the
  same partition, verifies the final write, and aborts non-zero on any surprise.
- `talosctl upgrade` believes an upgrade happened, so it proceeds through cordon, drain and reboot. That reboot is not
  enough: **no software-triggered reboot reloads U-Boot on this hardware**, including `talosctl reboot --mode
  powercycle`. Only a genuine power interruption does, so cycle the node's PoE port.
- After the power cycle, `talosctl read /proc/mounts` still shows efivars `ro`, which is misleading (it reflects a stale
  early-boot mount in `machined`'s namespace). The real test is a mount from inside a container, i.e. just run the real
  upgrade and watch "updating EFI variables" succeed.

### Full sequence per node

Control planes one at a time, with an `etcd-snapshot-backup.sh` run first. Checks after each node are in
[`../.claude/skills/rolling-node-change/SKILL.md`](../.claude/skills/rolling-node-change/SKILL.md).

0. **Check that the target tag is known good** (see "Pi 5: fork v1.14.7-1 breaks boot"), **and that the ESP is big enough:** `talos/tools/upgrade/check-esp.sh <node-ip>` (see "ESP size" below). Never upgrade a
   node that fails it.
1. If the node's firmware isn't fixed yet, patch it and power-cycle it as above. Otherwise skip this step.
2. Build the combined image on rpi5-1 (arm64, so no cross-compilation) and push it to `ttl.sh`, tagged `:24h` (the
   longest it keeps; `:4h` expired while worker-3 was being debugged). These nodes have no
   registry pull credential, so the image must be public wherever it's hosted:
   ```dockerfile
   FROM ghcr.io/yama6a/talos-raspberry-pi5:<target-tag>
   COPY u-boot.bin /overlay/artifacts/arm64/u-boot/rpi5/u-boot.bin
   ```
3. `talosctl upgrade --nodes <cp-ip> --image <combined image>`.
4. **Do not patch `.machine.install.image` afterward.** See "Machine-config install.image" below.

**If a node doesn't come back,** reflash it from the previous release's raw image, rejoin it to the cluster, and
`talosctl etcd remove-member` the stale entry from the two survivors first if the dead node is still listed.
Recoverable but physical; it isn't a re-run-the-command fix. See the fork's
[upstream.md](https://github.com/yama6a/talos-raspberry-pi5/blob/main/docs/upstream.md).

`talos-worker-3` takes the fork's plain tag, pinned by digest, in place of the combined image (see "Additional worker:
talos-worker-3").

The amd64 workers use the Image Factory instead: `talosctl upgrade --image factory.talos.dev/installer/<schematic-id>:<version>`.
`ghcr.io/siderolabs/installer:<version>` doesn't exist for recent releases.

## Pi 5: fork v1.14.7-1 breaks boot

**Fixed in fork `v1.14.8-3`,** which every Pi 5 node ran from 2026-12-16 until the move to `v1.14.9-1` on
2026-12-26. Reported upstream as
[yama6a/talos-raspberry-pi5#74](https://github.com/yama6a/talos-raspberry-pi5/issues/74). The outcome and the rollout
are in [Talos v1.14.8 on every node, Pi 5 boot fixed](../docs/todo/done/talos-v1-14-8-on-every-node-pi-5-boot-fixed.md).
It took two fork changes:

- [#77](https://github.com/yama6a/talos-raspberry-pi5/pull/77) (`v1.14.8-2`) turned off the mainline RP1 driver
  (`CONFIG_MISC_RP1`), as diagnosed below. The build now fails if a later change turns it back on.
- [#79](https://github.com/yama6a/talos-raspberry-pi5/pull/79) (`v1.14.8-3`) turned off stock Talos's PCI slot power
  driver (`CONFIG_PCI_PWRCTRL`). With only #77, `talos-worker-3` got its NIC back but not its NVMe: the
  `pcie@1000110000` host bridge registered and then stopped without enumerating the root port, and `pcie1-3v3` was
  switched off as unused about 30 s into boot. The node sat in maintenance mode with `META` and `STATE` missing.

Before trusting a new fork build on a Pi, check its kernel config (the release's `kernel-config-arm64.fragment`, or see
"Two RP1 drivers" below): `CONFIG_MISC_RP1` should be unset, and `CONFIG_MFD_RP1=y`. On 6.18 kernels
`CONFIG_PCI_PWRCTRL_SLOT` should be unset too. Since `v1.15.0-4` (Linux 7.3) the fork leaves the slot power driver on
(`CONFIG_PCI_PWRCTRL_GENERIC=y`), and all four Pis find their NVMe with it. The rest of this section is
the original diagnosis, kept for reference.

On 2026-11-25, upgrading `talos-worker-3` from v1.14.5 to a combined image built on `v1.14.7-1` left it boot-looping
with no network link. `v1.14.7-1` ships a different Raspberry Pi device-tree and overlay set from `v1.14.5-1`, and the
install writes it to the ESP.

- The v1.14.7 kernel (6.18.65) stopped at `rp1_pci 0002:01:00.0: enabling device` and reset.
- The v1.14.5 kernel (6.18.58), booted with the new device trees, logged `clk_rp1_xosc` not found and `rp1_pci` probe
  error -22. It found no NVMe or NIC and sat in maintenance mode.
- Not tested: the v1.14.7 kernel with the old device trees.

**Rolling back the kernel alone isn't enough; the device trees have to go back too.** How `talos-worker-3` was recovered:

1. Boot the Pi from a Raspberry Pi OS SD card.
2. On the NVMe's `BOOT` partition (`nvme0n1p3`), set `default` in `grub/grub.cfg` to the v1.14.5 slot.
3. On the ESP (`nvme0n1p1`), back up the `*.dtb` files and `overlays/`, then replace them with the ones in the
   `v1.14.5-1` image's firmware boot tree. Leave `config.txt`, `u-boot.bin` and `EFI/` alone.
4. Remove the SD card and boot.

Since its 2026-12-27 upgrade, `talos-worker-3` boots `v1.15.0-5` from one GRUB slot, and the other should hold `v1.14.9-1`
(the upgrade overwrites the inactive slot, so `v1.14.5-1` is gone from the disk). To roll back, select the other slot; if the
old kernel then fails to find its NIC or NVMe, restore that release's device trees and `overlays/` too, as above.

Getting the `v1.14.5-1` files onto the Pi: the jump box's firewall rejects inbound HTTP (correctly; don't open it), so
serve a tarball of the device trees and `overlays/` from a Mac on the Server VLAN (`python3 -m http.server --bind <mac-ip>`),
`curl` it from the Pi and check its SHA-256 before using it. A copy of the `v1.14.5-1` set is on the jump box at
`~/dtbcmp/fw-1.14.5-1`, and matches the image.

### `v1.14.7-2` fails the same way, and why (2026-12-04)

`talos-worker-3` was upgraded to a combined image on `v1.14.7-2` (pinned by digest, `sha256:9b52b7e2…`, with the
`hive.2` `u-boot.bin`; the ESP check was skipped because it always fails this node's layout). It rebooted and never came
back on the network, the same as with `-1`, and was recovered with the steps above. `-2` ships device trees byte-identical
to `-1`'s; only the kernel commit changed (`raspberrypi/linux@0509e035d8a0`, vs `3eddc9976f7a` in `-1` and
`7bc8e3ebb16d` in `v1.14.5-1`).

**Where it dies.** With `boot_delay=150` on the kernel line (the fork's kernel has `CONFIG_BOOT_PRINTK_DELAY`), the HDMI
console through the JetKVM is readable. The v1.14.7 kernel gets through USB, RTC and framebuffer init, brings up RP1's
PCIe link (`brcm-pcie 1000120000.pcie: link up, 5.0 GT/s PCIe x4`) and enumerates it (`[1de4:0001]`), and the last
lines before a hard reset (no panic or oops) are:

```
pci 0002:01:00.0: calling __UNIQUE_ID_of_pci_make_dev_node... took 43 usecs
rp1_pci 0002:01:00.0: enabling device (0000 -> 0002)
```

**Two RP1 drivers.** On the working v1.14.5 nodes the same probe runs and fails harmlessly, and a second driver takes
over:

```
rp1_pci 0002:01:00.0: enabling device (0000 -> 0002)
OF: resolver: node label 'clk_rp1_xosc' not found in live devicetree symbols table
rp1_pci 0002:01:00.0: probe with driver rp1_pci failed with error -22
rp1 0002:01:00.0: chip_id 0x20001927
```

`rp1_pci` is the upstream driver (`CONFIG_MISC_RP1`, which loads RP1's nodes as an overlay); `rp1` is Raspberry Pi's
downstream one (`CONFIG_MFD_RP1`, which expects RP1 in the board device tree, as Raspberry Pi's device trees have it).
Both fork kernels, `v1.14.5-1` and `v1.14.7-2`, build both in. (To check an image: `usr/install/arm64/vmlinuz.efi` is
a UKI whose kernel is a zstd EFI zboot image at the first `zimg` marker; decompress that payload and gunzip the config
between `IKCFG_ST` and `IKCFG_ED`. A running node's `talosctl read /proc/config.gz` gives the same.) Raspberry
Pi's own `bcm2712_defconfig` at `0509e035d8a0` enables only `CONFIG_MFD_RP1`. So on these device trees the upstream
driver always probes first and always fails, and its error path changed between the two kernels: the only
`drivers/misc/rp1` commit in the range is `bc01e7408d8a` ("misc: rp1: clear chained IRQ handlers on teardown"). That's
the leading suspect, not proven: the console captures were 4 s apart, so a few lines before the reset may be missing.
The likely fix is the fork building with `CONFIG_MISC_RP1` off, to match Raspberry Pi's config.

**Why the NVMe disappears too.** The v1.14.7 device trees add a `pcie1_3v3` regulator for the NVMe slot
(`pcie@1000110000`, `vpcie3v3-supply`) switched by RP1's GPIO 28 (Raspberry Pi commit `c68d8226d082`, "Add a regulator
for pcie 3v3"). So the NVMe can't power up until RP1 is working, and when RP1 fails the node loses its NIC and its disk
together. On v1.14.5 the NVMe link comes up before RP1's.

**Not the board revision.** `talos-worker-3` and all three control planes report `Raspberry Pi 5 Model B Rev 1.1`
(BCM2712 D0), and the regulator change is in the standard `bcm2712-rpi-5-b.dtb` too. Expect the control planes to fail
the same way. The EEPROM bootloader was current (2026-05-26), so it isn't that either.

## ESP size

The ESP is the FAT32 `EFI` partition holding `u-boot.bin`, the device trees, overlays and the bootloader. On nodes that
boot a UKI with systemd-boot, it also has to hold the new UKI (about 103 MiB for a v1.14.7 Pi 5 build) before the old
one is removed. Measured 2026-11-26:

| Node | ESP |
|---|---|
| control planes, `talos-worker-1` | 2.2 GB |
| `talos-worker-3` | 99 MiB |

`talos-worker-3` was written with `dd` from the fork's raw image (see its section), which carries a small fixed ESP. It
also uses a different layout: GRUB, with kernels in A/B slots on a separate 2 GB `BOOT` partition, so its small ESP
doesn't need to hold a kernel. An earlier version of this section blamed the failed v1.14.7 upgrade on the ESP running
out of room. That was wrong; see "Pi 5: fork v1.14.7-1 breaks boot".

- **Preflight:** [`tools/upgrade/check-esp.sh`](tools/upgrade/check-esp.sh) `<node-ip>` reads the partition size over
  the Talos API and fails under 400 MiB. [`tools/upgrade/upgrade-node.sh`](tools/upgrade/upgrade-node.sh) runs it first.
  It checks size only, so it fails `talos-worker-3` regardless of layout, and passing it says nothing about whether an
  image boots.
- **Provisioning a Pi node:** don't `dd` the raw image. Boot Talos in maintenance mode and `apply-config` with the
  combined image as `install.image`, so the installer lays out the disk. Expect the same 2.2 GB ESP as the control planes
  (untested on worker-3 so far; check with the preflight afterwards).

## Machine-config install.image

`talosctl upgrade --image <x>` does not rewrite `.machine.install.image`; only an explicit `talosctl patch
machineconfig` or `apply-config` does. Nothing running reads the field, but a wipe/reinstall or an `apply-config`
from a regenerated config does.

- **Workers:** after every upgrade, make it match the schematic and version just installed. It applies without a reboot,
  and must be a strategic-merge patch because JSON6902 is rejected on these multi-document configs:
  ```yaml
  machine:
    install:
      image: factory.talos.dev/installer/<schematic-id>:<version>
  ```
  `talosctl -n <worker-ip> get machineconfig -o yaml` shows the current value. (`talos-worker-3` is a Pi 5; see below.)
- **`talos-worker-3`:** its config holds a plain fork tag, which is now the right kind of image for this node (see
  "Additional worker: talos-worker-3"), but it isn't patched after upgrades, so it still names an older
  tag. Don't trust it for a reinstall; follow "Full sequence per node".
- **Control planes:** leave it at its stale value. The only value that looks right is the plain
  fork tag, which is exactly the image that reverts the U-Boot fix on the next install, and the real image is a
  one-off combined image on an ephemeral registry. If a Pi node ever needs a real reinstall, follow "Full sequence per
  node" from scratch; don't trust this field.

## Kubernetes discovery registry: leave the `kubernetes` one disabled (found/fixed 2026-09-18)

All 3 control planes were repeatedly logging (harmless-looking, but noisy)
warnings:

```
kubernetes registry node watch error ... nodes is forbidden: User
"system:node:talos-cp-X" cannot list resource "nodes" in API group "" at
the cluster scope: node 'talos-cp-X' cannot read all nodes, only its own
Node object
```

**Root cause, upstream:** Kubernetes 1.32+ tightened node RBAC so a
kubelet's own credentials can no longer `list`/`watch` all `Node` objects —
this broke Talos's legacy "Kubernetes discovery registry" (which relies on
exactly that) across the wider Talos community, not just here. Traced to
`internal/app/machined/pkg/controllers/cluster/kubernetes_pull.go` in
`siderolabs/talos`: the `KubernetesPullController` only skips its
watch/list attempt when `cluster.discovery.registries.kubernetes.disabled`
is `true`; otherwise it retries forever, 5-strikes-then-rebuild-client, and
fails identically every cycle.

**Root cause, this cluster:** `talosctl get discoveryconfig` showed cp-1
already correctly configured (`kubernetes` registry disabled, `service`
registry — the working `discovery.talos.dev`-backed one — enabled), but
cp-2 and cp-3 had it backwards (`kubernetes` enabled, `service` disabled)
— not just noisy, but meaning those two nodes had **zero working cluster
discovery** the whole time. The shared `controlplane.yaml` template on
rpi5-1 also had the broken setting, so this wasn't a fluke — cp-1 must have
been individually patched at some point without the fix being propagated
back to the template or the other two nodes.

**Fix applied** (JSON6902 patch, no reboot needed) — committed at
[`talos/patches/discovery-registry-fix.yaml`](patches/discovery-registry-fix.yaml):

```yaml
- op: replace
  path: /cluster/discovery/registries/kubernetes/disabled
  value: true
- op: replace
  path: /cluster/discovery/registries/service/disabled
  value: false
```

```bash
talosctl patch machineconfig -n <cp-ip> -p @discovery-registry-fix.yaml --mode=no-reboot
```

Applied to cp-2 and cp-3 (cp-1 was already correct); verified via
`talosctl get discoveryconfig` showing `registryKubernetesEnabled: false` /
`registryServiceEnabled: true` on all 3, and the warning no longer
recurring in `dmesg` past the in-flight retry counter it was already on.
Also fixed the same setting in the shared `~/talos/homelab/controlplane.yaml`
template on rpi5-1, so a future from-scratch control-plane node won't
reintroduce this.

## Workload isolation (Talos 1.14 feature): enabled 2026-10-01

[`patches/security-profile.yaml`](patches/security-profile.yaml) adds a `SecurityProfileConfig` document with
`workloadIsolation: true` to every node. CRI containerd, the kubelet and all pods now run in a dedicated PID + mount
namespace anchored by `sandboxd` (`talosctl -n <ip> service sandboxd`, `talosctl logs sandboxd`), which Talos can
tear down and relaunch without a full reboot if it dies.

It was held back on v1.14.1 by [siderolabs/talos#14374](https://github.com/siderolabs/talos/issues/14374), a startup
race between CRI and `sandboxd` that restart-looped every node for 1-3 minutes on every boot. v1.14.2 fixes it. No
boot showed the `sandbox namespace not available yet` error on any of the 6 nodes.

**Rollout (2026-10-01):** canary on talos-worker-2, then talos-worker-1, talos-worker-mbp, and talos-cp-1, -2, -3,
one at a time, each cordoned and drained first. Per node:

```bash
kubectl drain <node> --ignore-daemonsets --delete-emptydir-data
talosctl patch machineconfig -n <node-ip> -p @security-profile.yaml --mode=auto   # applies, does NOT reboot
talosctl reboot -n <node-ip> --wait
kubectl uncordon <node>
```

`talosctl patch machineconfig` takes `auto|no-reboot|staged|try` (there's no `reboot` mode), and `auto` doesn't reboot
for this document, so the explicit `reboot` is what turns isolation on. The patch appends a new document, so applying
it twice duplicates nothing but is pointless; check `get machineconfig -o yaml | grep workloadIsolation` first. It's
also appended to the `controlplane.yaml` and `worker.yaml` templates on rpi5-1 (backups `*.bak-20261001`), so new
nodes get it.

**What was checked on the canary, and held up:**

- **democratic-csi iSCSI still works.** A fresh `hexos-iscsi` PVC pinned to the isolated node provisioned, attached,
  mounted and took a write. This was the main risk: the deprecated *in-tree* iSCSI plugin breaks under isolation,
  but democratic-csi is a real CSI driver that does the attach in its own privileged pod. (The test PVC's `Retain`
  PV was switched to `Delete` so its zvol went away too.)
- **node-exporter still reports real host numbers.** Memory total, filesystem count, load and the `up` series on the
  isolated node matched its un-isolated neighbour. The `hostPID`/`/proc` concern turned out not to matter for the
  node-level collectors we use.
- Cilium, Authelia, ArgoCD, SigNoz and Prometheus all came back Healthy, `Watchdog` was the only alert firing, and
  the only restarts were the democratic-csi registrars, which restart on every node reboot anyway.

**Operational note:** draining talos-worker-mbp pushes most of its pods onto the other two workers, which have 8GB
each. worker-1 ended up at 99% of allocatable memory requests, and its node-exporter pod sat `Pending`
(`Insufficient memory`) after the node came back. Pods don't move back on their own, so delete a big movable pod
there (the SigNoz otel-collector was one) and let the scheduler place it on the emptier MBP, or wait for the
descheduler's nightly run. Let pods settle between nodes, and don't drain the MBP while another worker is mid-reboot.

## Container log size limits (added 2026-09-18)

Kubelet's `containerLogMaxSize`/`containerLogMaxFiles` were previously
unset, relying on kubelet's implicit defaults (`10Mi` × `5` files = 50Mi
ceiling per container). Made that explicit rather than implicit, via
`machine.kubelet.extraConfig` on all 5 nodes — committed at
[`talos/patches/kubelet-log-limits.yaml`](patches/kubelet-log-limits.yaml):

```yaml
- op: add
  path: /machine/kubelet/extraConfig
  value:
    containerLogMaxSize: 10Mi
    containerLogMaxFiles: 5
```

```bash
talosctl patch machineconfig -n <node-ip> -p @kubelet-log-limits.yaml --mode=no-reboot
```

Applied live to all 5 nodes (no reboot needed, no pod disruption). Also
updated in the shared `~/talos/homelab/controlplane.yaml` and `worker.yaml`
templates on rpi5-1 so a future from-scratch node gets this by default
rather than falling back to kubelet's implicit default.

**Why 50Mi/container is comfortable headroom, not a tight budget:** even
the worker with the most containers scheduled to it (30, vs. 64GB disk)
only implies ~1.5GB worst case — under 2.3% of that node's capacity, and
the real worst case is smaller still since several of those are DaemonSets
(`cilium`, `cilium-envoy`, `democratic-csi-node`, `node-exporter`) already
pinned one-per-node and unable to pile up further even if a node went
down. RAM (4GB/worker) is the actual binding constraint on how many
containers these boxes can run, not disk.


### Parallel image pulls (added 2026-09-27)

Kubelet pulls images one at a time by default. After the talos-worker-mbp
EPHEMERAL wipe on 2026-09-27 (see
[`../docs/utm-talos-worker.md`](../docs/utm-talos-worker.md)), re-pulling 40
images (3.58 GB compressed) took about 2.5 minutes, averaging well under
0.5 Gbps on a 2 Gbps link. [`patches/kubelet-parallel-image-pulls.yaml`](patches/kubelet-parallel-image-pulls.yaml)
sets `serializeImagePulls: false` and `maxParallelImagePulls: 5`. It's a
strategic-merge patch rather than a JSON patch like the log limits: an
`op: add` on `/machine/kubelet/extraConfig` replaces that whole map, which
would silently drop the log limits.

```bash
talosctl patch machineconfig -n <node-ip> -p @kubelet-parallel-image-pulls.yaml --mode=no-reboot
```

Applied live to all 6 nodes the same day. Only kubelet restarts; there's no
reboot and pods keep running. Also applied to the `controlplane.yaml` and
`worker.yaml` templates on rpi5-1. To check a node:

```bash
kubectl get --raw /api/v1/nodes/talos-worker-mbp/proxy/configz | jq '.kubeletconfig | {serializeImagePulls, maxParallelImagePulls, containerLogMaxSize}'
```

## Static nameservers (added 2026-09-30)

Nodes used to take their resolvers from DHCP (`.2` and `.3`, the Pi's
Ethernet and wlan0). That would have made them pick up the in-cluster
Unbound's address (`192.168.102.130`) as soon as it went into the Server
VLAN's DHCP, and nodes need DNS to pull the Unbound image, so they must not
depend on it. [`patches/nameservers.yaml`](patches/nameservers.yaml) pins
`192.168.102.2` (Compose's Unbound) and `1.1.1.1` (fallback; can't resolve
`.lan`). Static nameservers take precedence over DHCP-supplied ones. CoreDNS
forwards to the node's resolvers, so pods' external and `.lan` lookups use
this pair too.

```bash
talosctl patch machineconfig -n <node-ip> -p @nameservers.yaml --mode=no-reboot
talosctl -n <node-ip> get resolvers   # expect exactly .2 and 1.1.1.1
```

The patch appends to the list, so apply it once per node. Applied live to
all 6 nodes the same day, with no reboot, and to the `controlplane.yaml` and
`worker.yaml` templates on rpi5-1. The 2026-10-06 jump box swap kept Compose's
Unbound on `.2`, so this pair is still valid. Revisit it if Compose's Unbound
ever retires.

## Worker IPv6 routes: Thread and a static default (added 2026-10-28)

matter-server runs with `hostNetwork` on whichever worker it lands on, so the workers' own IPv6 routes decide
what it can reach. Two things are set per worker in `patches/workers/worker-*.yaml`; the interface name differs
per node (`ens18` on worker-1, `end0` on worker-3, `enp0s1` on worker-mbp), so neither lives in the shared
template.

- **Thread route** (`machine.sysctls`, `accept_ra_rt_info_max_plen: "64"`). The Office HomePod (the only Thread
  border router on the Server VLAN) advertises a route to the Thread mesh's prefix in its Router Advertisements,
  roughly every 3 minutes. The kernel ignores those routes by default. Check with
  `talosctl -n <ip> read /proc/net/ipv6_route` for a `fdda:78f8:6732::/64` route via the HomePod's link-local address.
- **Static IPv6 default route** (`machine.network.interfaces`, `::/0` via the UniFi gateway's link-local address,
  metric 2048). The gateway's RAs carry an 1800s lifetime but don't reliably reach these nodes, and nothing re-solicits
  one, so the RA-learned default route lapsed and the node lost IPv6 to other VLANs (found 2026-10-28: matter-server
  could not reach the Nest at its Cloud IoT ULA). The static route is the fallback; the RA-learned one (metric 1024)
  wins when present. Listing an interface turns off Talos's implicit DHCP, so each entry has `dhcp: true`.
- **Static ULA** (`machine.network.interfaces[].addresses`, `fd3d:b17d:9f8e:102::<IPv4 last octet>/64`, added
  2026-10-30). The same missing RAs also stop SLAAC from renewing the node's address (valid 24h), so 24 hours
  after a boot the workers had only link-local addresses. matter-server then had no source address to reach the
  Nest or the Thread lock, and both showed offline (the jump box, which does get the RAs, was unaffected). The
  static address is on the Server VLAN prefix; the jump box holds `::2`. Check with
  `talosctl -n <ip> get addresses` for the `fd3d:b17d:9f8e:102::` entry.

Applied live with `talosctl patch machineconfig --mode=no-reboot` (canary on worker-2 first with `--mode=try`). The
gateway's link-local address comes from its MAC (`1c:0b:8b:14:a5:d5`), so it needs updating if the gateway is replaced.

## Node NIC-speed labels (added 2026-09-28)

Each worker's per-node patch in [`patches/workers/`](patches/workers/) sets
`machine.nodeLabels` with `homelab.jakerobb.org/nic-speed-mbps`, the host's
link speed in Mbps:

| Node | Label | Link |
|---|---|---|
| `talos-worker-1` | `10000` | MS-A2, 10GbE |
| `talos-worker-mbp` | `2500` | 2018 MBP, 2.5GbE adapter |
| `talos-worker-studio` | `6000` | Mac Studio 10GbE, but the QEMU/vmnet-bridged VM measures ~6.0 Gbit/s sending, ~7.5 receiving |

The Pi worker gets `1000`. Control planes aren't labeled since they don't run workloads. The Studio's label is the
VM's measured speed, not the host NIC's, so re-measure and update it if the VM networking changes.

The value is an integer rather than `10GbE` so workloads can use
nodeAffinity's `Gt`/`Lt` operators. NetworkOptimizer
([`../manifests/network-optimizer/deployment.yaml`](../manifests/network-optimizer/deployment.yaml))
prefers `Gt 9999`, and
[`cilium/l2-announcement-policy-10g.yaml`](cilium/l2-announcement-policy-10g.yaml)
only lets `10000` nodes announce its LoadBalancer IP.

Talos applies `nodeLabels` live with no reboot. Set only the label with an
inline patch rather than re-applying the whole per-worker file:

```bash
talosctl patch machineconfig -n 192.168.102.31 -p '{"machine":{"nodeLabels":{"homelab.jakerobb.org/nic-speed-mbps":"10000"}}}' --mode=no-reboot
```

Use `.34` with `"2500"` for the MBP. Check with
`kubectl get nodes -L homelab.jakerobb.org/nic-speed-mbps`.

## Control-plane VIP (added 2026-09-18)

kubectl/OpenLens previously pointed at a single control-plane IP
(`192.168.102.11`), so any restart of that one node dropped the connection
until manually pointed at another CP. Added a Talos-native Virtual (shared)
IP — `192.168.102.10` — that floats across all 3 control planes via
gratuitous ARP, so any client only ever needs one endpoint. This is Talos's
own built-in VIP feature (`machine.network.interfaces[].vip`), not the
third-party kube-vip project — it works at the OS/network layer below
Kubernetes, so it doesn't depend on the API server already being up (unlike
kube-vip's typical leader-election-via-API-server approach).

Patch (committed at
[`talos/patches/control-plane/vip.yaml`](patches/control-plane/vip.yaml),
same content applied to all 3 CPs since these are cluster-wide settings, not
per-node):

```yaml
machine:
  network:
    interfaces:
      - interface: end0
        dhcp: true
        vip:
          ip: 192.168.102.10
  certSANs:
    - 192.168.102.10
cluster:
  controlPlane:
    endpoint: https://192.168.102.10:6443
  apiServer:
    certSANs:
      - 192.168.102.10
```

```bash
talosctl patch machineconfig -n <cp-ip> -p @vip.yaml --mode=no-reboot
```

Applied live to all 3 control planes (no reboot needed). Also updated in the
shared `~/talos/homelab/controlplane.yaml` template on rpi5-1.
`~/.kube/homelab.yaml`'s `server:` now points at the VIP instead of `.11`
directly.

**Gotcha: `talosctl patch machineconfig` appends to list fields (`certSANs`)
instead of replacing them** — patching with the full existing list plus the
new entry produces duplicates; patch with only the new entry and Talos
merges it in.

**Gotcha: `.10` collided with an existing device** — the first attempt
picked `192.168.102.10` without checking the LAN for existing users, and it
turned out to already be leased to a Zigbee coordinator (a
locally-administered/randomized MAC, so nothing in this repo's IP
conventions would have flagged it). The symptom was confusing: ICMP ping to
the VIP worked fine (the other device answered), but every TCP connection
was refused, and `cilium monitor` on the VIP-holding node showed *zero*
trace of the inbound SYN — proof the packets weren't even reaching the Pi.
Moved the Zigbee coordinator to `192.168.102.4` (`serial.port` in Zigbee2MQTT's configuration, formerly
`docker-compose/zigbee2mqtt/configuration.sops.yaml`, now in the cluster's data volume) before re-attempting, and confirmed via `ip neigh` that
`.10` resolved to the control plane's real MAC before proceeding.

Verified failover works: `talosctl -n 192.168.102.11 reboot` while watching
`talosctl -n <ip> get addresses` on the other two control planes — the VIP
moved to `talos-cp-2` within the outage window, and `kubectl` against
`https://192.168.102.10:6443` never dropped.

## Pi 5 NIC watchdog mitigation (added 2026-09-18)

Deployed as a `DaemonSet` on every arm64 node (`kubernetes.io/arch: arm64`; the
3 control-plane Pis, plus the Pi 5 worker once the jump-box swap adds it)
([`patches/control-plane/nic-watchdog-mitigation.yaml`](patches/control-plane/nic-watchdog-mitigation.yaml)),
looping every 30s to disable TSO/GSO offload and EEE (Energy Efficient
Ethernet) on `end0` via `ethtool`:

```
ethtool -K end0 tso off gso off
ethtool --set-eee end0 eee off
```

This is a known Raspberry Pi 5 onboard-NIC issue — the offload/EEE
combination can trigger a kernel `NETDEV WATCHDOG: end0: transmit queue
timed out` hang. Disabling both is the standard community mitigation.

**Why it has to keep running rather than being applied once:** these are
runtime `ethtool` settings, not persistent config — the kernel/driver
resets them to their (broken) defaults on reboot and on link
renegotiation/reset, and Talos being immutable has no native machine-config
knob or `udev`/`ethtool.conf`-equivalent hook to reapply them once at boot.
A `DaemonSet` that continuously re-asserts the settings is the practical
workaround given that constraint. If Talos ever exposes NIC offload/EEE
settings natively, this can likely be replaced with a proper machine-config
patch.

Not yet recorded: the specific symptom (e.g. an actual `NETDEV WATCHDOG` log
line) that prompted adding this, and whether it's been confirmed to prevent
recurrence since. Worth capturing here if/when that's dug up.

## Layout

- `cilium/` — Cilium Helm values, LB/L2-announcement CRDs, and the Gateway
  API `Gateway` (ingress), applied to the existing cluster.
- `patches/control-plane/` — Talos config patches for the existing 3 Pi
  control-plane nodes: per-node hostname patches (`cp1.yaml`/`cp2.yaml`/
  `cp3.yaml`) plus shared patches applied identically to all 3
  (`vip.yaml`, `oidc.yaml`, `metrics-bind-address.yaml`,
  `disable-flannel-kubeproxy.yaml`, `control-plane-resources.yaml`,
  `terminated-pod-gc.yaml`;
  `node-tuning-namespace.yaml`/
  `nic-watchdog-mitigation.yaml` are plain Kubernetes manifests applied via
  `kubectl`, not Talos machine-config patches).
- `patches/workers/` — per-node patches for the workers: the MS-A2 worker VM and
  the MBP (hostname plus the iSCSI kernel-module/extraMounts settings — see
  "iscsi-tools extension" below), and `worker-3.yaml` for the Pi 5 (see "Additional
  worker: talos-worker-3" below).
- `discovery-registry-fix.yaml`, `kubelet-log-limits.yaml`,
  `kubelet-parallel-image-pulls.yaml`, `nameservers.yaml`, `security-profile.yaml` — shared Talos machine-config patches
  applied to every node (control planes and workers alike).

## MS-A2 worker: decided values (2026-09-11, collapsed to one 2026-11-04)

This started as two workers (`talos-worker-1` and `-2`) on the MS-A2: with only
3 tainted control-plane Pis and a single worker, upgrading that one worker would
have left the cluster with zero schedulable capacity. That reasoning stopped
applying once the Pi (`talos-worker-3`) and the MacBook Pro VM joined as workers
on other machines, so on 2026-11-04 `talos-worker-2` was drained, deleted and
destroyed, and `talos-worker-1` was grown to 8 vCPU / 16GB RAM, then to 24GB on
2026-12-04 when the MS-A2 went to 64GB. (Two VMs on one
host shared its fate anyway, and each node cost about 1.5GiB of overhead.) Naming
is deliberately decoupled from "msa2" — more physical machines are coming later,
and a worker's name shouldn't imply which box it happens to run on today.

IP addressing convention on `192.168.102.0/24` (decided 2026-09-11): `.21-.29`
reserved for physical hosts, `.31+` for VMs — keeps the two cleanly separated
as more of each show up.

| Hostname | IP | MAC (fixed in Terraform) |
|---|---|---|
| `talos-worker-1` | `192.168.102.31` | `02:00:00:00:00:31` |

It needs a DHCP reservation on the UCG (matching the fixed MAC above). `.32` is
free again.

8 vCPU, 24GB RAM, the same as `talos-worker-mbp`. (Proxmox's `cores` is a vCPU count, not a physical-core
reservation — the host scheduler spreads vCPU threads across all 32 logical
threads/16 physical cores of the 8945HX as needed, so 8 vCPUs leaves comfortable
headroom.)

- **Image source:** Talos doesn't publish a plain qcow2 on GitHub releases anymore —
  VM images are built on demand via [Image Factory](https://factory.talos.dev).
  For v1.11.5 with no customizations (the stock/non-Pi5 installer):
  ```
  https://factory.talos.dev/image/376567988ad370138ad8b2698212367b8edcb69b5fd68c80be1f2ec7d603b4ba/v1.11.5/nocloud-amd64.qcow2
  ```
  Consumed by the `proxmox_download_file.talos_worker_image` resource in
  `terraform/proxmox/images.tf`, imported into the worker's disk.

## iscsi-tools extension (added 2026-09-15)

Both workers now run a schematic that adds the `siderolabs/iscsi-tools`
system extension, needed for democratic-csi's TrueNAS iSCSI driver to mount
volumes off HexOS. Generated via Image Factory:

```
curl -X POST --data-binary @- https://factory.talos.dev/schematics <<'EOF'
customization:
  systemExtensions:
    officialExtensions:
      - siderolabs/iscsi-tools
EOF
```

Schematic ID: `c9078f9419961640c712a8bf2bb9174933dfcf1da383fd8ea2b7dc21493f8bac`.

Applied to both existing workers **in place** via `talosctl upgrade
--nodes <ip> --image factory.talos.dev/installer/c9078f9419961640c712a8bf2bb9174933dfcf1da383fd8ea2b7dc21493f8bac:v1.11.5
--wait` — no VM rebuild needed, Talos swaps the installed image and reboots.
Talos handles cordon/drain automatically as part of the upgrade sequence.
`terraform/proxmox/images.tf` is updated to the same schematic so a
from-scratch worker rebuild matches what's actually running.

Verify with `talosctl -n <worker-ip> get extensions` — expect an
`iscsi-tools` entry alongside the `schematic` entry matching the ID above.

**Schematic ID changed with the v1.14.1 upgrade** — both workers now report
schematic `613e1592b2da41ae5e265e8789429f22e121aab91cb4deb6bc3c0b6262961245`
(confirmed 2026-09-21 via `get extensions` on both), which also picked up
`util-linux-tools` alongside `iscsi-tools`; current reference is
`factory.talos.dev/installer/613e1592b2da41ae5e265e8789429f22e121aab91cb4deb6bc3c0b6262961245:v1.14.1`.
Unlike the control planes, the amd64 workers have no firmware landmine, so after any
worker upgrade, make `.machine.install.image` match what was just installed (see
"Machine-config install.image" above).

## SELinux labels on iSCSI volumes (found 2026-09-23)

Talos runs SELinux in **permissive** mode (`selinux=1` on the kernel
cmdline), and its `auditd` service logs every AVC denial even though nothing
gets blocked. A freshly formatted `hexos-iscsi` ext4 LUN has no SELinux xattrs,
so every file on it is `unlabeled_t`, and every write a pod (`pod_t`) makes to
it is logged as a denial. For most apps that's background noise (worker-2 had
~90 AVCs in its last 2000 audit lines). ClickHouse (SigNoz), though, churns
parts constantly, and on `talos-worker-mbp` that came to **~300M audit records
in 19h** (`audit_lost` climbing ~25–50k/sec, `audit: rate limit exceeded`
every second in `talosctl dmesg`). That buries every other audit record
behind the rate limit. Nothing crashed and every health check stayed green.
(ClickHouse's own ~1.8-core CPU usage was *not* caused by this, despite the
timing: it stayed the same after the fix. It's part churn from small,
unbatched log inserts, a separate SigNoz tuning issue.)
The only place it showed up was `talosctl dmesg` /
`talosctl logs auditd`:

```
type=AVC ... avc: denied { write } ... comm="BgSchPool" ... dev="sdc"
  scontext=system_u:system_r:pod_t:s0 tcontext=system_u:object_r:unlabeled_t:s0 tclass=dir permissive=1
```

Fix, per [Talos's SELinux docs](https://docs.siderolabs.com/talos/v1.14/security/selinux):
put `context=system_u:object_r:ephemeral_t:s0` in the StorageClass
`mountOptions`
([`argocd/apps/democratic-csi/application.yaml`](../argocd/apps/democratic-csi/application.yaml)).
`ephemeral_t` is the label Talos gives its own user volumes, and pods can read
and write it. A `context=` mount labels the whole filesystem at mount time,
so no relabeling pass and no xattr writes are needed.

**Gotcha: the StorageClass option alone isn't enough.** democratic-csi runs
the util-linux `mount` inside its own node container, and libmount silently
drops every SELinux mount option (`context=`, `rootcontext=`, etc.) unless
libselinux's `is_selinux_enabled()` returns true. That function needs both a
mounted selinuxfs (Talos provides one) and an existing `/etc/selinux/config`,
which the Debian-based driver image doesn't ship. The first rollout
(2026-09-23) mounted cleanly, but `/proc/mounts` showed no `context=` and
files stayed `unlabeled_t`. `LIBMOUNT_DEBUG=0xffff` showed the option being
stripped before mount(2). Fix:
[`argocd/apps/democratic-csi/selinux-config.yaml`](../argocd/apps/democratic-csi/selinux-config.yaml),
a ConfigMap mounted at `/etc/selinux/config` in the node's csi-driver
container. Worth knowing for any other CSI driver on Talos that does its
mounting through userspace util-linux.

A StorageClass's `mountOptions` only get copied into **newly provisioned**
PVs. Every existing `hexos-iscsi` PV has to be patched by hand, and then its
pod has to be restarted so the volume is actually remounted with the new
option:

```bash
for pv in $(kubectl get pv -o jsonpath='{range .items[?(@.spec.storageClassName=="hexos-iscsi")]}{.metadata.name}{"\n"}{end}'); do
  kubectl patch pv "$pv" --type=merge -p '{"spec":{"mountOptions":["context=system_u:object_r:ephemeral_t:s0"]}}'
done
# then restart the consuming pods (ClickHouse first — it's the big one), e.g.
kubectl -n signoz delete pod chi-signoz-clickhouse-cluster-0-0-0
```

Verify on the node that the mount picked it up and the flood stopped:

A pod restart on the **same node** still triggers a full
NodeUnstage/NodeStage (verified), so deleting the pod is enough; there's no
need to scale anything to zero. Check `/proc/mounts` for `context=`, not
just a clean mount:

```bash
talosctl -n 192.168.102.34 read /proc/mounts | grep ephemeral_t
talosctl -n 192.168.102.34 logs auditd --tail 2000 | grep -c 'type=AVC'
talosctl -n 192.168.102.34 dmesg | tail -5   # no more "rate limit exceeded"
```

## democratic-csi registrar mount leak (found 2026-09-24)

When a `hexos-iscsi` volume moved between nodes, **recent writes to it
were silently lost**. Nothing crashed, every Application stayed
Synced/Healthy, and the pod came up fine on the new node. The only sign
was kernel messages in `talosctl dmesg` on the node the volume left:

```
EXT4-fs (sdb): shut down requested (2)
Buffer I/O error on dev sdb, logical block 90113, lost sync page write
JBD2: I/O error when updating journal superblock for sdb-8.
```

On the node it moved to, the next mount then logged `EXT4-fs (sdX): recovery
complete`. That journal replay means the filesystem was never cleanly
unmounted. Seen on authelia's PV (worker-2 → mbp, 2026-09-23 23:58Z,
3 seconds *after* democratic-csi's `NodeUnstageVolume` had returned
success) and on ClickHouse's PV on mbp (`lost async page write`, 17:09Z,
during the SELinux remount above).

**Cause:** the democratic-csi chart's `driver-registrar` sidecar mounts all
of `/var/lib/kubelet` as a hostPath with no `mountPropagation`, which is
hardcoded in the chart template. That container's mount namespace gets a
private copy of every iSCSI volume already mounted under `/var/lib/kubelet`
when it starts, and host unmounts never propagate into it. Later, when
NodeUnstage unmounts one of those volumes on the host, the registrar's copy
keeps the ext4 superblock alive. ext4 only flushes when the last reference
is unmounted, so dirty data is still in the page cache when democratic-csi
logs out of the iSCSI session. The kernel then drops the dead device and
shuts the filesystem down, and anything that wasn't fsync'd is gone.
Confirmed by comparing mount tables: the registrar's
`/proc/<pid>/mountinfo` listed ZooKeeper's and ntfy's volumes on mbp, and
Prometheus's and signoz-db's on worker-2. Those were exactly the volumes
already mounted when the node DaemonSet last rolled (2026-09-23 ~17:09Z).
Any of those pods moving would have lost data the same way.

The mount only exists for the registrar's `--mode=kubelet-registration-probe`
liveness check, which has been a no-op since node-driver-registrar v2.9.0.

**Fix:** `node.driverRegistrar.enabled: false` in the chart values, plus a
standalone registrar DaemonSet that mounts only the driver's socket
directory and `plugins_registry`
([`argocd/apps/democratic-csi/node-driver-registrar.yaml`](../argocd/apps/democratic-csi/node-driver-registrar.yaml)).
The chart has no way to add containers to, or override mounts on, the node
DaemonSet, so this couldn't be done through values alone. The same leak is
worth checking for on any other CSI driver added later: look for a
sidecar that mounts the kubelet dir with `mountPropagation` unset.

Rolling this out restarts the `democratic-csi-node` pods. That's safe: the
old registrar containers exiting just drops their extra references, while the
host mounts stay put and in use. Verify after the rollout:

```bash
kubectl get csinode -o custom-columns=NODE:.metadata.name,DRIVERS:.spec.drivers[*].name
# every worker still lists org.democratic-csi.iscsi
kubectl -n democratic-csi get pods -o wide
# on each worker, the registrar's mount table has no iSCSI devices:
PID=$(talosctl -n 192.168.102.34 processes | awk '/csi-node-driver-registrar/{print $2}')
talosctl -n 192.168.102.34 read /proc/$PID/mountinfo | grep -c ' - ext4 '   # expect 0 (its own hostPaths are xfs)
```

Then move a PVC-backed pod (e.g. `kubectl -n ntfy delete pod -l app.kubernetes.io/name=ntfy`
after cordoning its node) and check the old node's `talosctl dmesg` for
the *absence* of `shut down requested` / `lost ... page write`.

## Additional worker: talos-worker-mbp (added 2026-09-22)

A third worker, built from an idle 2018 15" MacBook Pro (32GB RAM, on the
Server VLAN via a Plugable TBT3-UDV dock) running Talos in a UTM VM —
deliberately temporary, a stopgap until a Mac Studio (96GB RAM) joins as a
worker in ~November 2026. Hosts [SigNoz](../argocd/apps/signoz/) for cluster
observability; its persistent storage is entirely on `hexos-iscsi`
specifically so this node stays disposable — retiring it later is just
cordon/drain, no data migration.

**Update (2026-12-05): not retiring it yet.** `talos-worker-studio` joined
alongside it rather than replacing it. Two nodes more than the cluster strictly
needs means an outage and planned maintenance can happen at the same time.

**Update (2026-11-27): it no longer runs in UTM.** The VM runs under QEMU as a root
LaunchDaemon, like the Studio's. See
[`docs/mbp-worker-qemu.md`](../docs/mbp-worker-qemu.md).

**Deliberate exception to the "naming decoupled from hardware" rule** (see
"MS-A2 workers: decided values" above): named `talos-worker-mbp`, not
`talos-worker-3`. That rule exists so a worker's name doesn't imply which box
it runs on *long-term* — doesn't apply here since this node is explicitly
short-lived and hardware-identified on purpose. (The Mac Studio's worker was
first planned as a decoupled `talos-worker-4`. It is `talos-worker-studio`
instead, chosen 2026-11-04: with this many different machines, a name that says
where the node runs is easier to keep straight than a number.)

`192.168.102.34` (next free `.31+` slot), MAC `02:00:00:00:00:34`, same
`iscsi-tools`+`util-linux-tools` schematic and version as the Proxmox
workers (see "iscsi-tools extension" above) — same command to check for
drift later: `talosctl -n 192.168.102.34 get machineconfig -o yaml`.

Not Terraform-managed (no Proxmox involved — this is a real physical Mac, out
of `terraform/proxmox/`'s scope) — provisioned by hand per
[`docs/utm-talos-worker.md`](../docs/utm-talos-worker.md), written generically
enough to reuse for the Mac Studio.

**Gotchas found provisioning this node (both fixed, worth knowing for the
Mac Studio's turn):**
- **The Factory `nocloud-amd64.qcow2` image doesn't work for a plain
  UTM/QEMU import the way it does for the Proxmox workers.** Booting it
  directly gets stuck forever at `downloading config {platform: nocloud}` —
  `apid`'s maintenance service never starts (`service[apid](Waiting): Waiting
  for config to be ready`), because the `nocloud` platform variant expects a
  real NoCloud metadata source (cidata ISO or network service) and doesn't
  fall back to interactive maintenance mode the way a bare-metal boot does.
  Fix: boot from the Factory **`metal-amd64.iso`** instead (same
  schematic/version) as a CD-ROM, with the target qcow2 still attached as the
  real boot disk — `metal` platform goes straight into interactive
  maintenance mode, `talosctl apply-config --insecure` installs onto the
  qcow2 disk normally, and the ISO can be detached after.
- **The shared `~/talos/homelab/worker.yaml` template on rpi5-1 had a stale
  `install.image`** (`ghcr.io/talos-rpi5/installer:v1.11.5`, an arm64 Pi5
  image, never updated when the Proxmox workers moved to the Factory
  schematic image) — caught by generating this node's config from that
  template and comparing against the live Proxmox workers' actual
  `install.image` before trusting it. Fixed directly on rpi5-1 (not
  committed — same as the rest of `~/talos/homelab/`, see "Where the secrets
  actually live" above). **`install.disk` was already correct as-is
  (`/dev/nvme0n1`)** and deliberately *not* changed to this node's
  `/dev/sda` — that field is genuinely hypervisor-specific (UTM/QEMU's
  imported disk shows up via SATA/AHCI emulation, not virtio-blk-as-NVMe like
  Proxmox), so it stays a per-node patch override
  ([`patches/workers/worker-mbp.yaml`](patches/workers/worker-mbp.yaml)),
  same pattern as the hostname/iSCSI overrides every worker patch already
  carries.
- The Factory qcow2's default disk size is a few GB, same as the Proxmox
  workers' image before Terraform's `size = 64` grows it on import — UTM
  doesn't grow it automatically, so it needed a manual resize to 64GB before
  installing (see the runbook).

**Found and fixed after the fact (2026-09-22): recurring
`NodeClockNotSynchronising` alerts.** Root cause was the kernel's
clocksource, not NTP — Talos's own NTP sync (`time.cloudflare.com`) was
never actually wrong (`talosctl get timestatus` showed synced throughout).
Under QEMU/UTM, the hypervisor briefly pausing/scheduling the vCPU makes
the kernel's `acpi_pm` watchdog misread ordinary scheduling jitter as real
TSC drift; dmesg showed escalating `"clocksource: timekeeping watchdog...
wd-wd read-back delay"` warnings roughly every 10-20 minutes since boot,
eventually demoting the clocksource entirely
(`"Marking clocksource 'tsc' as unstable"`) — node-exporter's kernel timex
metric flapped during those windows even though nothing was really wrong.
Standard fix for this exact false-positive-under-virtualization pattern:
`tsc=reliable` on the kernel command line. **Confirmed this only works as
a Factory schematic customization
(`customization.extraKernelArgs: [tsc=reliable]`), not the
`machine.install.extraKernelArgs` machine-config field** — Talos accepts
that field silently but warns `"extra kernel arguments are not supported
when booting using SDBoot"` and never actually applies it (verified: kernel
cmdline unchanged after a no-reboot patch). Fixed by requesting a new
schematic with the same `iscsi-tools`+`util-linux-tools` extensions plus
that kernel arg, then a real `talosctl upgrade --image
factory.talos.dev/installer/0b0257c7d2fd5e4693af3859e726ce2216f60d8456d330009efb1ac249789386:v1.14.1`
(reinstalls the boot entry with the arg actually baked in — confirmed via
`talosctl read /proc/cmdline` showing `tsc=reliable` post-upgrade). Same
`install.image` drift as always after a `talosctl upgrade` — patched
separately, and
[`patches/workers/worker-mbp.yaml`](patches/workers/worker-mbp.yaml)
updated to match. **Likely worth baking into the Mac Studio's schematic
from the start** rather than waiting to hit the same alert again — real
hardware (the Proxmox workers) isn't affected, only UTM/QEMU VMs are.

## Additional worker: talos-worker-studio (added 2026-11-06)

Talos in a QEMU/HVF VM on the Mac Studio (M5 Ultra, 96GB). Planned as the replacement for `talos-worker-mbp`, it now
runs alongside it (see that section's 2026-12-05 update). Named for its host rather than the decoupled `talos-worker-N`
scheme, as `-mbp` is. The runbook, with the reasoning, is
[`../docs/studio-worker-and-ram-upgrade.md`](../docs/studio-worker-and-ram-upgrade.md) (Phase 2); the VM's files are in
[`../scripts/studio-worker/`](../scripts/studio-worker/).

- **Address:** `192.168.102.36`, MAC `02:00:00:00:00:36` (set on the VM's NIC, with a UCG DHCP reservation). Static ULA
  `fd3d:b17d:9f8e:102::36`. Interface `enp0s2`, disk `/dev/vda`.
- **Image:** the standard Image Factory schematic `85824046c9070c5b1dbcd4c6673157d7cd6d78785c10c3dc03a1b0f2a50c1615`
  (arm64), without `tsc=reliable` (an x86 workaround). Per-node config:
  [`patches/workers/worker-studio.yaml`](patches/workers/worker-studio.yaml).
- **Size:** 16 vCPUs, 40 GiB. `vmnet-bridged` on the host's 10GbE, which QEMU can only drive at about 6-7.5 Gbit/s
  (one packet thread), hence `nic-speed-mbps: "6000"`.
- **Runs as** a root LaunchDaemon, not under UTM, so it survives a FileVault unlock to the login window with no GUI
  session. Host metrics: [`../docs/mac-host-metrics.md`](../docs/mac-host-metrics.md).

## Additional worker: talos-worker-3 (added 2026-10-06)

The fourth Raspberry Pi 5 node in the cluster, and the fourth worker. It's the 16GB Pi that was rpi5-1 until the jump box swap
([`../docs/jump-box-swap.md`](../docs/jump-box-swap.md)), now with a fresh 256GB NVMe SSD (2230). A smaller 4GB Pi
took over as rpi5-1 using the original 1TB SSD. This node is permanent, unlike `talos-worker-mbp`, so it has a normal
decoupled name (the Mac Studio's worker is `talos-worker-studio`, named for its host like `-mbp`).

- **Address:** `192.168.102.35`, MAC `88:a2:9e:2b:0c:2d` (UniFi DHCP reservation). `.33` is TrueNAS, so the next
  free `.3x` slot was used rather than the `.21`-`.29` "physical host" range, matching `talos-worker-mbp` (`.34`).
- **ESP is only 99 MiB** and it boots through GRUB, because of how it was written. See "ESP size". It's on fork
  `v1.15.0-5`, after the `v1.14.7-1`, `v1.14.7-2` and `v1.14.8-2` builds failed to boot it (see "Pi 5: fork v1.14.7-1
  breaks boot").
- **Image:** the control planes' Pi 5 image, `ghcr.io/yama6a/talos-raspberry-pi5` `v1.14.2-1`, written as a raw disk
  image (`metal-arm64-rpi5.raw.xz`, `dd` from the new Pi booted from SD) with `/u-boot.bin` on the EFI
  partition swapped for the `hive.2` build (see "Pi 5 U-Boot fix"). So it
  starts with the fixed U-Boot and doesn't need that tooling before its first upgrade. The image already contains
  `iscsi-tools` and `util-linux-tools`. Its kernel has `iscsi_tcp` built in (`CONFIG_ISCSI_TCP=y`), so unlike the
  other workers the patch has no `kernel.modules` entry.
- **Config:** [`patches/workers/worker-3.yaml`](patches/workers/worker-3.yaml) (hostname, `nic-speed-mbps: "1000"`,
  install image/disk and the iSCSI `extraMounts`), applied on top of the shared `worker.yaml` template, which already
  has the shared patches folded in: `talosctl machineconfig patch worker.yaml -p @talos/patches/workers/worker-3.yaml
  -o worker-3.yaml`, then `talosctl apply-config --insecure -n 192.168.102.35 --file worker-3.yaml`. (The shared JSON6902
  patches can't be re-applied to the multi-document template.)
- **Upgrades use the fork's plain tag,** pinned by digest, not the control planes' combined image. GRUB needs no EFI
  variables, so this node doesn't need the `hive` U-Boot. Since `v1.14.8-3` it runs the stock U-Boot 2026.10. The
  maintainer asked for the image as shipped when testing the fix, and it was. `upgrade-node.sh` can't be used as is,
  because its ESP preflight always fails this node: drain, then `talosctl -n 192.168.102.35 upgrade --image
  ghcr.io/yama6a/talos-raspberry-pi5@sha256:<digest> --wait --timeout 15m`, then the checks in the
  rolling-node-change skill. Give the digest without a tag: with `:<tag>@sha256:<digest>` the node pulls the image, then
  fails with `installer image ... not found in containerd store` (seen 2026-12-26; nothing is written, so just retry). The `install.image` in its config is the plain tag, so the config renders and applies.
- **NIC watchdog:** `nic-watchdog-mitigation.yaml` now selects `kubernetes.io/arch: arm64`, so it covers this node (same
  onboard NIC) as well as the control planes.
- **Cilium L2:** it matches the generic `homelab-l2-announce` policy but not the 10G one (1GbE), like the MBP.
- **Kubelet** matches the other nodes (v1.37.4). The jump box's `worker.yaml`, `worker-3.yaml`, `worker-studio-full.yaml` and
  `controlplane.yaml` pin it too, and `upgrade-k8s` doesn't touch those files, so bump them by hand after each
  Kubernetes upgrade (see the rolling-node-change skill).
- **Provisioning log:** built and test-booted in maintenance mode from the new Pi before the window, joined at
  15:08 on 2026-10-06, cordoned on registration, audited (all 74 cluster images have arm64 builds) and uncordoned the same day.

## Talos kernel logs (added 2026-10-05)

The Image Factory workers (`talos-worker-1`, `-mbp` and `-studio`) send their kernel logs to SigNoz. Each one's
Image Factory schematic carries
`talos.logging.kernel=udp://192.168.102.2:5140/`, which makes Talos push every kernel message (and the
`user`-facility Talos messages that share the ring buffer), one JSON object per UDP datagram. The Compose
Vector on rpi5-1 listens on `5140/udp` (`talos_kernel` source in
[`../docker-compose/vector/vector.yaml`](../docker-compose/vector/vector.yaml)) and forwards it to SigNoz over
OTLP, with `source_type=talos-kernel` and `k8s.node.name` set from the sender's IP. The "Kernel storage error"
alert ([`../terraform/signoz/alert-kernel-storage.tf`](../terraform/signoz/alert-kernel-storage.tf)) fires on
disk-failure lines.

**Why:** on 2026-09-29 and 2026-10-05, writes to Prometheus's own iSCSI volume hung for 180 seconds. The kernel
failed them, ext4 logged "potential data loss", and Prometheus later panicked and lost head-chunk data.
`ISCSIVolumeIOStall` didn't fire, since it reads the same Prometheus whose disk stalled. This path doesn't
depend on Prometheus, and it works while a node's kubelet or pod network is down. (A DaemonSet reading
`/dev/kmsg` was considered and dropped for that reason.)

| Schematic | ID | Used by |
|---|---|---|
| `iscsi-tools`, `util-linux-tools`, kernel-log arg | `85824046c9070c5b1dbcd4c6673157d7cd6d78785c10c3dc03a1b0f2a50c1615` | talos-worker-1, -studio |
| the same plus `tsc=reliable` | `fc5e78730c2f3ed1f1939294d5cf2340c160d940f03994daf3ca4fbaf022f203` | talos-worker-mbp |

Both were rolled out 2026-10-05 with `talosctl upgrade --image factory.talos.dev/installer/<id>:v1.14.2`, one
node at a time, then `talosctl patch machineconfig -p '{"machine":{"install":{"image":"<same>"}}}'` (a
strategic-merge patch; the JSON6902 form is rejected on multi-document configs). The kernel arg only takes
effect through a schematic, not `machine.install.extraKernelArgs`; see the `tsc=reliable` section below.
`terraform/proxmox/images.tf` still points at the older v1.11.5 schematic, as before, so a from-scratch worker
rebuild should use one of these IDs.

- **Volume:** a reboot re-sends about 1,000 lines (60-125KB); steady state is a trickle.
- **Control planes and `talos-worker-3` don't send kernel logs.** They boot the custom Pi 5 image, which doesn't
  take a schematic, and the control planes use local NVMe rather than iSCSI. `talos-worker-3` does have iSCSI
  volumes, so it's the one most worth revisiting.
- **New nodes:** bake the arg into their schematics, and add their IP to the `nodes` map in the Vector
  transform so `k8s.node.name` is right (an unmapped node shows up under its IP). Also add a worker's IP to `nut_v4` in the rpi5-1 host firewall
  ([`../docs/rpi5-1-firewall.md`](../docs/rpi5-1-firewall.md#adding-a-node)), or `nut-exporter` can't read the UPS from it. The Pi 5 worker
  (`talos-worker-3`) can't take a schematic, so it's the open problem; see "Additional worker: talos-worker-3".
- **Receiver address:** the arg is baked into each node's boot entry, so changing `.2` or the port means
  another upgrade per node. The swapped jump box kept `.2`.

## kube-apiserver OIDC trust for Authelia (added 2026-09-21)

Headlamp ([`argocd/apps/headlamp/`](../argocd/apps/headlamp/application.yaml))
supports native OIDC login, but that turned out to mean something different
than expected: it hands the user's Authelia ID token straight to the
**Kubernetes API server** as the request's bearer credential (the same
pattern as a `kubectl` OIDC auth plugin), not just an app-level login screen
the way ArgoCD's OIDC is. Discovered live — first login attempt got
`invalid_client` (a separate, already-fixed Authelia-side issue), then once
that cleared, "The cluster did not accept your sign-in... Its API server
may not trust this OIDC provider," because nothing had ever told
`kube-apiserver` to trust `auth.jakerobb.org`.

Fix, committed at
[`talos/patches/control-plane/oidc.yaml`](patches/control-plane/oidc.yaml)
(applied to all 3 control planes, no reboot needed — same
`cluster.apiServer.extraArgs` mechanism as the metrics-bind-address fix
below):

```yaml
cluster:
  apiServer:
    extraArgs:
      oidc-issuer-url: https://auth.jakerobb.org
      oidc-client-id: headlamp
      oidc-username-claim: email
      oidc-username-prefix: '-'
```

```bash
talosctl patch machineconfig -e <cp-ip> -n <cp-ip> -p @oidc.yaml --mode=no-reboot
```

- **`oidc-client-id: headlamp`** — reuses the existing `headlamp` OIDC
  client (`argocd/apps/authelia/application.yaml`) as the trusted audience,
  rather than registering a separate client just for Kubernetes. Headlamp
  is the only thing presenting these tokens to the API server today; add a
  distinct client/audience if a second OIDC-native app ever needs direct
  Kubernetes API access.
- **`oidc-username-claim: email`**, same reasoning as ArgoCD's own RBAC
  section above — Authelia's `sub` claim is an opaque per-user UUID, useless
  as an RBAC subject. Kubernetes also skips its usual `<issuer>#` username
  prefix automatically for the `email` claim, confirmed live (the
  ClusterRoleBinding below matches the bare email with no prefix); the
  explicit `-` prefix override is there for clarity, not because the
  implicit skip was in doubt.
- **No `oidc-groups-claim`**: RBAC binds the single email identity directly
  (see below) rather than a group, matching the "cluster-admin, no per-user
  distinction" call already made for Headlamp's own ServiceAccount
  (`manifests/headlamp/clusterrolebinding.yaml`'s comment).
- **No `oidc-ca-file`**: `auth.jakerobb.org` carries a real Let's Encrypt
  cert (cert-manager), already covered by `kube-apiserver`'s default system
  CA trust — confirmed working with no CA override needed. Would only be
  necessary for an internal/private CA.
- **RBAC:** a `ClusterRoleBinding` (`oidc-admin`, committed at
  [`manifests/headlamp/clusterrolebinding-oidc-user.yaml`](../manifests/headlamp/clusterrolebinding-oidc-user.yaml),
  applied directly rather than waiting on a git-push-then-ArgoCD-sync round
  trip during the initial live test) binds Kubernetes username
  `jakerobb@gmail.com` to `cluster-admin` — same subject as ArgoCD's own
  `policy.csv` admin rule, just expressed as native Kubernetes RBAC instead
  of ArgoCD's own RBAC system.
- **Rollout, one control plane at a time:** patched cp1, waited for its
  `kube-apiserver` static pod to pick up the new args (confirmed via its
  live `command` args, not just `Running` status — the pod's reported AGE/
  restart count didn't reliably reset on this kind of update, so checking
  the actual flags was the only trustworthy signal), then cp2, then cp3.
  Each individual node's direct IP (and, briefly, the VIP itself whenever
  it happened to be sitting on the node currently restarting) returned
  connection-refused for a few seconds mid-restart — expected, and why
  Talos's own docs and this repo's other rolling changes check the VIP or
  another node rather than hammering the one that's momentarily down.
- **Also updated** the shared `~/talos/homelab/controlplane.yaml` template
  on rpi5-1 (same `cluster.apiServer.extraArgs` block) so a future
  from-scratch control-plane node gets this by default.

## kube-scheduler / kube-controller-manager metrics bind address (fixed 2026-09-20)

Both components' secure metrics port (`:10259` / `:10257`) defaulted to
Talos's built-in `--bind-address=127.0.0.1` — invisible from outside the
node, so `kube-prometheus-stack`'s Prometheus (running in-cluster, not on
the host network) got `connection refused` scraping either one. This was
**silent**: the pods themselves were `Running`/healthy the whole time, only
their metrics endpoint was unreachable — surfaced by Prometheus's own
`TargetDown`/`KubeSchedulerInstanceUnreachable`/
`KubeControllerManagerInstanceUnreachable` alerts (which nobody saw, since
no Alertmanager existed yet either — see the kube-prometheus-stack section
below).

Fix, committed at
[`talos/patches/control-plane/metrics-bind-address.yaml`](patches/control-plane/metrics-bind-address.yaml)
(applied to all 3 control planes, no reboot needed):

```yaml
cluster:
  controllerManager:
    extraArgs:
      bind-address: 0.0.0.0
  scheduler:
    extraArgs:
      bind-address: 0.0.0.0
```

```bash
talosctl patch machineconfig -n <cp-ip> -p @metrics-bind-address.yaml --mode=no-reboot
```

Safe to expose: both ports serve HTTPS with the same TLS-client-cert/token
auth as the rest of the control plane, not the deprecated insecure port —
binding `0.0.0.0` doesn't remove any auth. Verified via Prometheus's
`/api/v1/targets`: all 6 targets (`kube-scheduler` + `kube-controller-manager`
× 3 nodes) went from `down`/`connection refused` to `up` immediately after
each pod restarted. Also applied to the shared
`~/talos/homelab/controlplane.yaml` template on rpi5-1 so a future
from-scratch control-plane node won't reintroduce this.

## etcd metrics

Talos runs etcd as a host service rather than a static pod, so
kube-prometheus-stack's default etcd `Service` (selector `component=etcd`)
matched nothing — Radar flagged it as "No endpoints", and the chart's etcd
alerts and dashboard never had data. etcd also serves `/metrics` only on its
TLS client port by default, which Prometheus can't scrape without a client
cert.

Fix: each node's per-node patch
([`cp1.yaml`](patches/control-plane/cp1.yaml),
[`cp2.yaml`](patches/control-plane/cp2.yaml),
[`cp3.yaml`](patches/control-plane/cp3.yaml)) binds etcd's metrics listener
to that node's own IP rather than `0.0.0.0`:

```yaml
cluster:
  etcd:
    extraArgs:
      listen-metrics-urls: http://192.168.102.11:2381   # cp2 .12, cp3 .13
```

```bash
talosctl patch machineconfig -n <cp-ip> -p @cpN.yaml --mode=no-reboot
```

**The patch alone does nothing: etcd has to restart to read it, and on Talos
that means rebooting the node.** The apply reports "without a reboot" and
changes the machine config, but etcd keeps running with its old flags and
`:2381` never starts listening. `talosctl service etcd restart` isn't an
option either: the API refuses it ("doesn't support restart operation via
API"). This applies to any `cluster.etcd.extraArgs` change.

Roll it one node at a time, cp1 → cp2 → cp3 (rolled 2026-10-11; the VIP and
the etcd leader each moved once, briefly). For each node:

1. Patch it, then `talosctl -n <ip> reboot`.
2. Wait for `kubectl get node` to show `Ready` (a minute or two), and confirm
   the reboot with `talosctl -n <ip> read /proc/uptime`, which should be a
   few seconds-to-minutes old. Don't trust the API answering as proof.
3. `talosctl -n 192.168.102.11,192.168.102.12,192.168.102.13 etcd status`
   shows 3 members, one leader, and matching raft indexes.
4. `curl http://<ip>:2381/metrics` returns `etcd_*` series.

Quorum needs 2 of 3, so never start the next node before the previous one is
back. Expect a burst of `ContainerStatusUnknown` cilium-operator pods while a
node shuts down; "Terminated pod GC threshold" below is why they now clean
themselves up.

The kube-prometheus-stack side (`kubeEtcd.endpoints` pointing at the three
node IPs, port 2381) lives in
[`argocd/apps/kube-prometheus-stack/application.yaml`](../argocd/apps/kube-prometheus-stack/application.yaml),
and the EndpointSlice that actually connects the Service to them in
[`etcd-endpointslice.yaml`](../argocd/apps/kube-prometheus-stack/etcd-endpointslice.yaml)
beside it. ArgoCD excludes the `Endpoints` object the chart renders, so the
addresses go in as a slice, and Prometheus is set to discover targets through
EndpointSlices (`prometheusSpec.serviceDiscoveryRole`) so it reads it.

Unlike the scheduler/controller-manager ports, `:2381` is plain HTTP with no
auth. It serves metrics only (no keys or data), and binding to each node's own
IP keeps it off the VIP and loopback, but it is still reachable from the LAN;
there is no Talos ingress firewall configured on the control planes.

## Terminated pod GC threshold

Observed 2026-10-11, after the etcd metrics rollout restarted each control plane. A `cilium-operator` replica
scheduled to a node that was shutting down was rejected by the kubelet (`NodeShutdown`), and the ReplicaSet controller
immediately recreated it, which was rejected again: 74 `Failed` pods in about 10 seconds on `talos-cp-2`. The operator
tolerates `not-ready`, so it hits this on every control-plane reboot. Nothing was broken (the deployment stayed 2/2),
but kube-controller-manager only collects terminated pods past `--terminated-pod-gc-threshold`, default 12500, so they
would have stayed forever.

[`patches/control-plane/terminated-pod-gc.yaml`](patches/control-plane/terminated-pod-gc.yaml) sets it to 100:

```yaml
cluster:
  controllerManager:
    extraArgs:
      terminated-pod-gc-threshold: "100"
```

```bash
talosctl patch machineconfig -n <cp-ip> -p @terminated-pod-gc.yaml --mode=no-reboot
```

This only restarts that node's kube-controller-manager static pod (no etcd restart, no reboot). Do the nodes one at a
time anyway, and wait for the new pod to be Running. Also applied to the shared `~/talos/homelab/controlplane.yaml`
template on rpi5-1.
