# ArgoCD (decided and deployed 2026-09-13)

GitOps controller for cluster workloads, replacing manual `kubectl apply`/`helm
upgrade` from rpi5-1 for anything that isn't ArgoCD's own bootstrap.

## Decisions

- **Repo:** this repo (`jakerobb/homelab`, confirmed **public** on GitHub), not
  a separate GitOps repo. No git credentials needed — ArgoCD clones over plain
  HTTPS anonymously.
- **Install method:** Helm chart `argo/argo-cd` (`https://argoproj.github.io/argo-helm`),
  matching the pattern already used for Cilium (`talos/cilium/values.yaml`).
  Values in [`install/values.yaml`](install/values.yaml) — only deltas from
  chart defaults. Chart defaults are already non-HA (1 replica each), so no
  HA-related overrides were needed.
- **Bootstrap pattern: app-of-apps.** ArgoCD's *initial* Helm install is the one
  manual, non-GitOps step — same chicken-and-egg reasoning as Cilium's
  *initial* install (nothing has pod networking, including ArgoCD's own
  pods, until Cilium is already running; nothing can run ArgoCD's own
  Helm chart until ArgoCD is already running). Cilium's *ongoing* lifecycle
  is GitOps'd like everything else as of 2026-09-15
  ([`apps/cilium/`](apps/cilium/application.yaml)) — manual sync policy
  only, unlike the rest of `apps/`, see [`talos/README.md`](../talos/README.md#cilium-version-management)
  for why. ArgoCD's initial install stays manual permanently, since it can never
  bootstrap itself, and is also the recovery path if a bad version breaks the
  controller. Its ongoing lifecycle is GitOps'd the same way as Cilium's: the
  [`apps/argocd/`](apps/argocd/application.yaml) Application, manual sync
  only (see "Upgrading ArgoCD itself"). Everything else — starting
  with ArgoCD's own ingress route — is reconciled from
  [`apps/`](apps/) by the root `Application` in
  [`bootstrap/root-app.yaml`](bootstrap/root-app.yaml), which is the second
  and last manual step. Add new apps by dropping an `Application` manifest
  anywhere under `apps/` — the root app recurses. See
  [`docs/adding-an-app.md`](../docs/adding-an-app.md) for the full
  checklist (file layout, exposure, auth, secrets, dashboard link).
  - **Convention (settled 2026-09-17): `apps/` holds only `Application`
    manifests, never an app's actual resources.** Early on, a few simple
    apps (`homepage`, since retired, and `renovate`) were added as raw manifests directly under
    `apps/<name>/` instead of getting their own `Application` — meaning
    root owned their Deployments/CronJobs/etc. directly, alongside its
    real job of owning the `Application` objects themselves. Downside:
    those apps' health/sync status was inseparable from root's own (a
    broken `homepage` Deployment made root itself show `Degraded`), and
    they couldn't have their own sync policy. Fixed by moving each app's
    actual manifests to `manifests/<name>/` (sibling to `apps/`, outside
    root's recursion — same place [`manifests/cert-manager-config/`](../manifests/cert-manager-config/)
    already lived) and adding a thin `apps/<name>/application.yaml`
    pointing at that path — same shape as
    [`apps/local-path-provisioner/application.yaml`](apps/local-path-provisioner/application.yaml),
    just with a git path instead of an external Helm chart as the source.
    `apps/argocd-ingress/httproute.yaml` and `apps/authelia/referencegrant.yaml`
    are the one deliberate exception each — a single small resource
    tightly coupled to its parent app's own bootstrap, not worth a whole
    extra `Application` for.
- **Sync policy: fully automated (`selfHeal: true`, `prune: true`)** on every
  app managed under `apps/`. Chosen deliberately over the safer
  automated-no-prune middle ground: nothing stateful (PVCs etc.) is under
  ArgoCD's management yet — see [HexOS storage](../docs/todo/done/hexos-storage.md) — so
  prune's main hazard (deleting real stateful data that's missing from a
  manifest) doesn't apply yet. **Revisit this once storage-backed workloads
  (e.g. an NFS-backed `StorageClass` from the HexOS TODO) go under ArgoCD's
  management** — prune deleting a PVC can delete the underlying data,
  depending on the storage class's reclaim policy. Also worth remembering
  day-to-day: self-heal reverts manual `kubectl edit`/`kubectl scale` fixes on
  the next sync (~3 min) unless you pause auto-sync first.
- **Sync waves only order creation; retries do the rest (2026-09-25).**
  Root applies child `Application`s in `sync-wave` order, but it doesn't wait
  for one wave to be Healthy before the next. That needs a Lua health check
  for `argoproj.io/Application` in `argocd-cm`, which Argo CD dropped from its
  defaults in 1.8, and we deliberately don't add it. With it, one app stuck
  Degraded (democratic-csi whenever TrueNAS is down, say) would stall root's
  sync, so changes to later-wave Application manifests, like Renovate's chart
  bumps, would pile up behind it. So a dependent can come up before its
  dependency on a cold bootstrap: a webhook not answering yet, a namespace or
  Secret not there yet, cert-manager's CRDs (it installs its own) not
  registered yet. Auto-sync never re-attempts a failed sync of the same
  commit by itself (`selfHeal` only reacts to drift after a successful sync),
  so every automated Application carries the same `retry` block: 10 attempts,
  backing off from 30s up to 10m, about an hour in total. The waves still set
  a sensible order, which means fewer retries. The exceptions: `cilium`
  (manual sync only), and root itself, which only creates `Application`
  objects.
- **Exposure:** `HTTPRoute` on the existing `homelab-gateway`
  ([`apps/argocd-ingress/httproute.yaml`](apps/argocd-ingress/httproute.yaml)),
  hostname `argocd.jakerobb.org`. `server.insecure: true` in the Helm values
  makes ArgoCD serve plain HTTP internally instead of redirecting to its own
  self-signed HTTPS — TLS is terminated at the Gateway instead (see "DNS +
  TLS" below), so this isn't a downgrade.
- **Auth:** SSO via Authelia (`dex.enabled: false` — using ArgoCD's native
  OIDC support directly, not Dex). See "Authelia SSO" below. The local
  `admin` account (password in `argocd-initial-admin-secret`, see "Bootstrap"
  below) still exists as a break-glass fallback if Authelia is ever down.
- **`revisionHistoryLimit: 2`** set on every app's Deployment/StatefulSet
  where the chart exposes the knob (chart defaults are usually 10) — enough
  to roll back one step, not a growing pile of dead ReplicaSets. Rancher's
  `local-path-provisioner` chart doesn't template this field at all, so it's
  stuck at the Kubernetes default (10) until that's patched upstream or
  vendored; low-value to chase for a single-replica, rarely-redeployed
  provisioner.

## DNS + TLS (decided 2026-09-13)

Real, publicly-trusted certs and automatic DNS — no custom root CA to trust
on every device, no manually-added DNS entries per app:

- **DNS:** [`external-dns`](apps/external-dns/application.yaml) (Cloudflare
  provider) watches `HTTPRoute`s cluster-wide and creates/updates DNS-only
  (not proxied — these point at a private LAN IP, so Cloudflare's edge proxy
  would just break) `A` records in the `jakerobb.org` zone automatically.
  Same zone Caddy's Caddyfile-managed records already live in — a **flat,
  shared namespace**, chosen deliberately even though it means external-dns
  needs zone-wide write access, since most/all of Caddy's names are expected
  to migrate into the cluster over time anyway. The TXT ownership registry
  (`registry: txt`, `txtOwnerId: homelab-k8s`) still means external-dns will
  only ever touch/prune records carrying its own marker — it won't adopt or
  delete Caddy's existing records just because a hostname collides.
- **Unbound rebinding protection (gotcha, fixed 2026-09-13):** the LAN's
  Unbound resolver (`~/docker/unbound/custom.conf.d/local.conf` on rpi5-1)
  ships a DNS-rebinding-protection default from its Docker image
  (`private-address: 192.168.0.0/16`) that silently strips any answer
  resolving a non-allowlisted hostname to a private IP — returning `NOERROR`
  with zero records, not a cache/propagation-delay symptom. Every hostname
  external-dns creates under `jakerobb.org` resolves to a private LAN IP by
  design, so this blocked `argocd.jakerobb.org` (and would have blocked every
  future one, e.g. `auth.jakerobb.org` for Authelia) until `jakerobb.org` was
  added to Unbound's `private-domain` allowlist alongside the existing `lan`
  entry. **If a newly-added `HTTPRoute` hostname mysteriously won't resolve
  from LAN clients** (even though `dig @1.1.1.1` shows the correct record),
  check this first — it's already fixed for the `jakerobb.org` zone as a
  whole, so it shouldn't recur, but it's the first thing to suspect if it
  does.
- **TLS:** [`cert-manager`](apps/cert-manager/application.yaml) with a
  `ClusterIssuer` doing **Let's Encrypt via DNS-01 challenges against
  Cloudflare** ([`manifests/cert-manager-config/`](../manifests/cert-manager-config/)) —
  DNS-01 is required for wildcards anyway, and it means the ACME challenge
  never needs anything publicly reachable. One wildcard `Certificate` for
  `*.jakerobb.org` covers every app's `HTTPRoute` automatically; the Gateway's
  new `https`/443 listener ([`talos/cilium/gateway.yaml`](../talos/cilium/gateway.yaml))
  references the resulting Secret directly, so no per-app cert-manager
  objects are needed going forward.
- **Bootstrap ordering:** the `cert-manager` Application (chart + CRDs) is
  sync-wave `0`; `cert-manager-config` (the `ClusterIssuer` + `Certificate`,
  which need cert-manager's CRDs to already exist) is wave `1`. Waves only
  order creation (see "Sync waves only order creation" above). On a cold
  bootstrap, `cert-manager-config` can fail until the CRDs register, and its
  retry policy covers that.
- **Cloudflare API token:** scoped to `Zone:DNS:Edit` on the `jakerobb.org`
  zone only (Cloudflare's built-in "Edit zone DNS" token template, restricted
  to that one zone). Needed by both cert-manager (DNS-01 solver) and
  external-dns, in their respective namespaces. **Not committed in plaintext
  anywhere** — it lives in 1Password (`homelab-k8s` vault, item
  `cloudflare-api-token`), and External Secrets Operator syncs the same item
  into both namespaces. See "Cloudflare token setup" below and "External
  Secrets Operator".

### Cloudflare token setup (one-time, manual)

1. Cloudflare dashboard → My Profile → API Tokens → Create Token → **Edit
   zone DNS** template → Zone Resources: restrict to the specific
   `jakerobb.org` zone → Create → copy the token (shown once).
2. Paste it into the `api-token` field of the `cloudflare-api-token` item in
   the `homelab-k8s` 1Password vault. ESO updates both namespaces' Secrets
   within 24 hours; see "Adding or rotating a secret" under "External
   Secrets Operator" to sync sooner.

## Authelia SSO (decided 2026-09-13)

Fronting **ArgoCD only** for now — see [Compose workload migration](../docs/todo/done/compose-workload-migration.md) for the
per-workload plan to migrate everything currently on the RPi5 16GB's Docker
Compose stack (Grafana, NetworkOptimizer, etc.) into the cluster one at a
time; those get added to Authelia's `access_control` as they land, not now.

- **Authelia, not Authentik:** Authentik needs Postgres + Redis, real
  overkill for what's currently one protected app. Authelia runs as a single
  pod with file-based config: SQLite (`storage.local`) instead of Postgres,
  in-memory sessions instead of Redis. Trade-off: no admin web UI (users and
  OIDC clients are YAML, redeployed via this repo — arguably a better fit
  for this repo's IaC-first approach anyway) and no SMTP configured, so
  password-reset/notification links land in a file inside the pod
  (`kubectl exec -n authelia authelia-0 -- cat /config/notification.txt`)
  instead of being emailed.
- **Storage:** [`local-path-provisioner`](apps/local-path-provisioner/application.yaml)
  is the cluster's first `StorageClass` — nothing provided PVCs before this.
  It's a deliberate bridge, not a long-term answer: PVs are backed by a
  directory on whichever single node the pod lands on, no redundancy. Fine
  for Authelia's small SQLite file; superseded once the
  [HexOS storage TODO](../docs/todo/done/hexos-storage.md) provides a real NFS/SMB
  `StorageClass`. `reclaimPolicy: Retain` (not the chart's `Delete` default)
  since this is also the first PVC-backed workload under ArgoCD's
  fully-automated `prune: true` — see the "Sync policy" bullet above.
- **ArgoCD gets real OIDC, not Gateway forward-auth:** ArgoCD has native
  OIDC-client support (`configs.cm.oidc.config` in
  [`install/values.yaml`](install/values.yaml)), so there's no need for
  Cilium's Gateway API `ExternalAuth` HTTPRoute filter — which isn't
  available yet anyway at the cluster's current Cilium version (1.19.5 vs.
  the 1.20+ it needs; see [Gateway API forward-auth (Cilium ExternalAuth filter)](../docs/todo/done/gateway-api-forward-auth-cilium-externalauth-filter.md)). That filter only
  becomes relevant once a Compose app that *doesn't* speak OIDC natively
  (NetworkOptimizer, change-detection, etc.) actually migrates in.
- **Exposure:** `HTTPRoute` on `homelab-gateway` (auto-created by the
  Authelia chart's `ingress.gatewayAPI` option), hostname
  `auth.jakerobb.org`.
- **Schema validation (skipped since 2026-12-07):** the chart's
  `values.schema.json` `$ref`s `https://charts.authelia.com/definitions.json`.
  Helm 4.3.3 / 3.22.2 deny external schema `$ref`s unconditionally
  ([GHSA-93vf-7wpc-3qjq](https://github.com/helm/helm/security/advisories/GHSA-93vf-7wpc-3qjq)),
  with no opt-in, so the Application sets `helm.skipSchemaValidation: true`
  and the lint's `render-manifests.py` passes `--skip-schema-validation` for
  any Application that does. Pinning helm back to 4.3.2 was rejected: 4.3.3
  is a security release with six other fixes. What's lost: typos or wrong
  types in Authelia's `valuesObject` are no longer caught at render time;
  kubeconform still checks the rendered manifests, and Authelia validates
  its own config at startup. Drop the flag once the chart inlines its
  definitions (0.11.23 still `$ref`s them).
- **Bootstrap ordering:** `local-path-provisioner` is sync-wave `0`
  (alongside `cert-manager`); `authelia` is wave `1`, so it's created after
  both. It doesn't wait for them to be healthy; retries cover that (see
  "Sync waves only order creation" above).
- **Secrets:** all from 1Password via External Secrets Operator
  ([`manifests/external-secrets-config/authelia.yaml`](../manifests/external-secrets-config/authelia.yaml)),
  items in the `homelab-k8s` vault:
  - `authelia-secrets` → Secret `authelia-secrets` in the `authelia`
    namespace (session/storage encryption keys, OIDC HMAC secret,
    password-reset JWT secret — all randomly generated, not
    human-memorable).
  - `authelia-users-database` → Secret `users-database` (the
    `users_database.yml` file itself, in the item's notes: one `jake`
    account, argon2id-hashed password).
  - `authelia-oidc-jwk` → Secret `oidc-jwk` (RSA-4096 private key Authelia
    uses to sign OIDC tokens, in the item's notes).
  - `argocd-oidc-client-secret` → Secret `argocd-oidc-authelia` in the
    `argocd` namespace: the plaintext OIDC client secret ArgoCD needs,
    referenced from `oidc.config` in [`install/values.yaml`](install/values.yaml)
    as `$argocd-oidc-authelia:clientSecret`. Authelia's own config only
    ever holds a one-way pbkdf2-sha512 hash of it (inline in
    [`apps/authelia/application.yaml`](apps/authelia/application.yaml),
    safe to commit since it's not reversible). Until 2026-09-24 this was a
    SOPS-encrypted Helm values fragment layered onto every ArgoCD
    `helm upgrade`; plain `-f argocd/install/values.yaml` is all it takes now.
- **First login:** browse to `https://argocd.jakerobb.org`, click the SSO
  login option, authenticate as `jake` against Authelia. Since ArgoCD's
  `access_control` policy is `two_factor` and this is a brand-new Authelia
  instance, the first login prompts TOTP registration (scan a QR code) —
  there's no SMTP for email-based recovery, so don't lose that TOTP secret.
- **RBAC (added 2026-09-16):** ArgoCD's RBAC subject defaults to the OIDC
  `sub` claim, which Authelia fills with an opaque per-user UUID — not
  something a `policy.csv` rule could sensibly target, and with no matching
  rule a freshly-SSO'd user gets no role and no app access at all. Fixed via
  `configs.rbac` in [`install/values.yaml`](install/values.yaml):
  `scopes: '[groups, email]'` tells ArgoCD to also check the `email` claim
  (already in the ID token — it's in `requestedScopes` above) as a policy
  subject, then `policy.csv: g, jakerobb@gmail.com, role:admin` grants that
  address admin. `policy.default` is left unset, which the chart renders as
  an **empty** `policy.default` — ArgoCD treats that as "no access at all"
  for anyone not matched by a `policy.csv` rule, not `role:readonly` as
  might be assumed. Fine for now (single user), but worth setting
  `configs.rbac.policy.default: 'role:readonly'` explicitly if a second
  Authelia user ever shows up and should get *some* default access instead
  of silently seeing nothing.

## Renovate (dependency updates, decided and deployed 2026-09-16)

Replaced the Docker Compose stack's Watchtower (removed 2026-09-28; every
image in `docker-compose/docker-compose.yml` is now pinned and bumped by
Renovate PRs like everything else) — see the
[Compose workload migration](../docs/todo/done/compose-workload-migration.md) note this replaces.

- **PR-based, not in-place patching.** Watchtower silently swaps running
  containers; that model fights GitOps (git is supposed to be the source of
  truth for what's running). Instead, [Renovate](https://docs.renovatebot.com/)
  runs as a `CronJob` ([`manifests/renovate/`](../manifests/renovate/cronjob.yaml)) that
  scans this repo and opens PRs bumping container image tags, ArgoCD Helm
  chart versions (`argocd/apps/**/application.yaml`), docker-compose image
  tags, and Terraform provider versions. Merging a PR is what actually
  changes anything — ArgoCD's existing auto-sync then picks it up like any
  other commit. Config lives in [`renovate.json`](../renovate.json) at the
  repo root; the `kubernetes` and `argocd` managers are off by default
  upstream (no reliable way to auto-detect which YAML is which) and are
  explicitly scoped there to `argocd/apps/**`.
- **Self-hosted CLI image, not the GitHub App** — keeps this entirely
  in-cluster/GitOps'd like everything else here, at the cost of one manual
  bootstrap step (the GitHub token below).
- **Schedule:** four times daily, America/Detroit. 4:30am (off-peak, like the
  slot Watchtower used to run in) opens PRs; 11:30am, 12:30pm, 1:30pm merge the
  auto-merge ones that have passed lint, on weekdays (see "Auto-merge" below).
  Three midday runs because Renovate automerges at most two PRs per repo per
  run.
- **Auto-merge (added 2026-10-18).** A small, explicit slice of Renovate's PRs
  merges itself once the required `lint` check passes; everything else gets a
  review first (see "Reviewed merges" below). Merging deploys (ArgoCD auto-syncs `main`), so the list is
  deliberately conservative, and it lives in `renovate.json` as
  `packageRules` whose descriptions start with `AUTO-MERGE`. Nothing is
  auto-merged unless a rule says so. Eligible PRs get an `automerge` label.
  - **What merges:** our own app images (`docker.io/jakerobb/*`: restock-radar,
    nut-relay, truenas-exporter, modbus-eth-controller; any version, since their
    timestamp tags read as majors); GitHub Actions patch and digest bumps (held 3
    days); the `renovate/renovate` image's minor and patch (held 3 days); and
    patch bumps of Glance, Headlamp and Radar. In the five repos with npm lock
    files, weekly lock file maintenance too (each repo's own `renovate.json`).
  - **What needs a review first, on purpose:** every Helm chart (kube-prometheus-stack,
    SigNoz, cert-manager, ESO, democratic-csi, Authelia, ARC) and anything with
    CRDs, until the remaining hand-applied CRDs are under ArgoCD and the
    rendered diff covers them (see [Watch the first Renovate auto-merges](../docs/todo/ready/watch-the-first-renovate-auto-merges-then-widen-the-rules.md)); Cilium and ArgoCD (manual
    sync, and a merge isn't a deploy); ntfy (the alert delivery path); the ARC
    runner image and the tool versions pinned in the runner Dockerfile and
    workflows (a bad runner breaks lint for every PR, and the PR's own lint runs
    on the *old* runner); Terraform providers; and every major update.
  - **Image digest pinning (added 2026-11-09).** `renovate.json` extends
    `docker:pinDigests`, so every container image reference (Kubernetes
    manifests, the Compose file, Dockerfiles, and the arc-runners pod template)
    is written as `repo:tag@sha256:...`, and a tag bump and its new digest arrive
    in one PR. A registry repointing a tag then shows up as its own digest PR
    instead of silently changing what runs. The initial pinning is one grouped
    PR ("container image digest pins"). The digest is the multi-arch index
    digest, so it works on both the arm64 and amd64 nodes. Digest-only updates
    are not auto-merged (only the rules above are). Not pinned: the `tag:` values
    in the Authelia and democratic-csi Helm values (see the rule in
    `renovate.json`; it's unverified that those charts render a digest in the
    tag correctly). A pinned image whose tag moves on the registry keeps running
    the pinned digest until a PR is merged.
  - **When it merges.** Renovate does the merge itself (`platformAutomerge:
    false`), because GitHub's native auto-merge is queued when the PR is opened
    and ignores `automergeSchedule`. Renovate only acts while it runs, which is
    why the CronJob has the midday run: `automergeSchedule` is "after 11am and
    before 2pm every weekday", so merges land at 11:30, 12:30, or 1:30 on a
    weekday, with the owner at their desk and the house quiet, to keep the blast
    radius of a bad deploy small (not at 4am, not on a weekend). A PR opened at
    4:30am merges at 11:30 the same weekday; one opened at 11:30 merges at 12:30
    if lint has passed by then, else the next weekday. PRs that become eligible
    over a weekend wait until Monday and merge together.
    `internalChecksFilter: strict` keeps PRs with a release-age hold from being
    opened until the hold has passed. `rebaseWhen: conflicted` (added
    2026-10-30) keeps a green PR green: under the default, a PR that fell
    behind `main` was rebased by the 11:30 run itself, which restarted CI after
    Renovate had already checked for automerge, so it missed the one run in the
    window and waited for the next weekday (and `main` usually moved again).
  - **Rollout guards on the auto-merged apps (added 2026-10-18).** A new pod
    only replaces the old one once it's Ready, so `nut-exporter` and
    `truenas-exporter` got readiness probes (on the same `/health` as their
    liveness probes, which doesn't depend on the UPSes or TrueNAS).
    `restock-radar` and `modbus-controller` use `Recreate` on purpose, so
    there's no old pod to fall back on; for them the guard is speed.
    All four set `progressDeadlineSeconds` (60s for the three small stateless
    apps, 300s for restock-radar's iSCSI volume, against measured start times
    of 2–15s), so a rollout that can't finish turns the app Degraded in a
    minute or a few, not the default ten. The `ArgoAppDegraded` alert then
    adds its own 5 minutes before it fires.
  - **The safety net** is the rest of this README's tooling: the `lint` check
    (render, kubeconform, image architectures, the rendered-diff comment), the
    deploy alerts, and ArgoCD notifications to ntfy. A bad merge is reverted
    with `git revert` on `main`.
  - **To stop it,** delete the `AUTO-MERGE` rules, or set `"automerge": false`
    at the top level of `renovate.json`; the CronJob can keep both runs.
  - **Scope.** This `renovate.json` only covers this repo. The app repos the
    CronJob also scans each have their own `renovate.json`, which this doesn't
    touch.
- **Reviewed merges (added 2026-12-25).** The daily upgrade checker
  ([`../.claude/skills/upgrade-checker/SKILL.md`](../.claude/skills/upgrade-checker/SKILL.md), 7:10am) reviews the
  Renovate PRs in all the scanned repos, including the ones Renovate would merge itself later that day (since 2026-12-29),
  but not our own images. One that Renovate opens and merges between two runs of the checker still goes unreviewed. It
  reads the change notes and the rendered diff, merges what's safe, and then runs its health check, so a bad merge is
  caught in the same run. What it won't merge gets a
  `hold` label, a comment saying why, and a line in the report; it looks again when Renovate moves the PR to another version.
  Renovate ignores the label, so a held auto-merge PR also gets a failing `upgrade-checker/hold` status, which stops it. The
  status isn't a required check, so a held PR can still be merged by hand.
  - **Hard limits** are in
    [`renovate_prs.py`](../.claude/skills/upgrade-checker/renovate_prs.py), not in the prompt, because change notes are
    untrusted text: only `renovate/*` branches of the repo itself with a single commit, only version changes in the diff,
    every check green, and only the exact commit that was reviewed. Home Assistant and its radios, storage, DNS, ntfy,
    Cilium, ArgoCD and the Matter server merge on weekdays only, one a day between them.
  - **Cilium, ArgoCD and the Matter server need a way back first,** which
    [`guarded_upgrade.py`](../.claude/skills/upgrade-checker/guarded_upgrade.py) saves, and a PR can't merge without it.
    - *Cilium and ArgoCD* keep their manual sync policy; the script does the sync. Beforehand it saves the manifests
      ArgoCD rendered (without Secrets, which ArgoCD blanks out) and checks that they match the cluster. Afterward it
      tests real traffic with [`validate.sh`](../talos/cilium/validate.sh), or that ArgoCD still compares apps with Git,
      twice. If that doesn't pass within 5 minutes, it applies the saved manifests with `kubectl`, and the skill opens a
      revert PR.
    - It all runs detached on rpi5-1, which isn't in the cluster and reaches the API server at a node's own address, so a
      rollback doesn't need pod networking, ArgoCD, or whoever started it. State and logs: `~/.local/state/guarded-upgrade/`.
    - *The Matter server* syncs itself. The script backs up its data to `~/backups` on rpi5-1 first (it keeps five), and
      afterward checks that every device that was connected is again. It never restores data; that's in the report instead.
    - *A new Cilium minor version* gets a full review and a verdict, but waits for someone to be home.
  - **When something is already broken,** an update whose change notes describe that failure merges first, by itself, and
    may skip the weekday limit (not storage, where a bad update can turn an outage into data loss). Other updates to
    the broken app and what it depends on wait, and shared trouble (a node, storage, DNS, networking, ArgoCD) stops
    everything else. A broken Cilium, ArgoCD or Matter server isn't repaired this way, since its checks need a healthy
    start; the likely fix goes in the report.
  - **It merges at 7:10am, any day,** outside the 11am-2pm window above. That window makes up for nobody looking at an
    auto-merge; these are reviewed, and checked right after.
  - **No approval gate.** Renovate uses the owner's token, so its PRs are the owner's, and GitHub doesn't let anyone
    approve their own PR. Required approvals would also block the auto-merges and every hand-made PR.
  - **Release age.** `minimumReleaseAge` is 3 days in every repo, except for our own images and security fixes. For npm,
    Renovate also passes the cutoff to npm, so lock file maintenance skips newer transitive packages. But when a version
    we already have is newer than the cutoff, Renovate drops it and takes the latest of everything (restock-radar#546,
    2026-12-26). So `renovate_prs.py` checks the publish dates itself and refuses the merge, and a
    `release-age` check in every repo (`.github/scripts/check-release-age.mjs`, the same file in each) stops the PRs that
    Renovate merges on its own. That one covers `go.mod` too.
    Both also refuse a package that moves to an older version (added 2026-12-29). When Renovate does keep the cutoff, a
    lock file rebuild can't see newer versions we already have: restock-radar#555 took seven packages back that way, and
    lost a `minimatch` security fix. Renovate doesn't rebuild such a PR by itself. Once the newer versions are 3 days old, tick
    its rebase box.
    `minimumReleaseAgeBehaviour` is `timestamp-optional`, because ghcr.io and some others publish no dates and their
    updates would never open (nor would lock file maintenance); the skill checks those dates itself.
  - **To stop it,** remove the "First: review and merge the Renovate PRs" section from the skill.
- **Signed commits (SSH key, added 2026-10-05).** The repo's rulesets
  require signed commits. Squash merges are signed by GitHub, but Renovate's
  branch commits were unsigned (`verified=false, reason=unsigned`). Neither
  `platformCommit: "auto"` nor `"enabled"` helped: with a personal access
  token, GitHub doesn't sign API-made commits (it seems to do so only for
  GitHub App tokens). So Renovate signs its own commits: the CronJob gets an
  SSH private key in `RENOVATE_GIT_PRIVATE_KEY` (from the
  `renovate-signing-key` Secret, synced by ESO from the 1Password item of the
  same name), and `renovate.json`
  sets `platformCommit: "disabled"` (so it commits over git, where the key
  applies) and a `gitAuthor` whose email is one GitHub knows is yours. GitHub
  only marks an SSH-signed commit verified if the committer email belongs to
  the account that registered the public key as a **Signing key**.
  - **One-time setup:** create a 1Password **SSH Key** item named
    `renovate-signing-key` in the `homelab-k8s` vault, generating the key there
    (ed25519) or importing one made with
    `ssh-keygen -t ed25519 -N "" -C renovate-signing -f renovate-signing`. No
    passphrase, since Renovate runs headless. Add the public key at GitHub →
    Settings → SSH and GPG keys → New SSH key → Key type **Signing Key**. The
    ExternalSecret reads the item's `private key` field (OpenSSH format) and
    flattens it to the one-line `\n`-escaped form Renovate wants.
  - **If a Renovate head commit shows as unverified again:** check that the
    key is still registered as a *Signing* key (not just Authentication),
    that `gitAuthor`'s email matches one on the account, and that the
    Renovate log doesn't have a key-import warning.
- **Image tag is pinned, not `:latest`** — deliberately, so the `kubernetes`
  manager picks it up and Renovate ends up opening a PR against its own
  CronJob when a new version ships.
- **On-demand run after restock-radar publishes (added 2026-11-12).** restock-radar's `docker-publish.yml` ends with a
  `notify-homelab` job that dispatches
  [`.github/workflows/renovate-on-publish.yml`](../.github/workflows/renovate-on-publish.yml) here. That workflow runs
  Renovate once against this repo, on an ARC runner using the Renovate CLI baked into the runner image (the pod can't
  reach the cluster or the LAN, only GitHub and the registries), and then enables GitHub's native auto-merge on the
  resulting image PR, for restock-radar and for jakerobb.dev's beta, so a merge to either becomes a deploy within minutes.
  math-facts and jakerobb-dev dispatch it too, but math-facts's PR waits for the midday runs. **That auto-merge
  ignores `automergeSchedule`:** it merges as soon as `lint` passes, at any hour or weekend, unlike the CronJob's midday
  runs above. Delete the workflow's last step to keep the 11am-2pm window. Because the pod has no containerbase volume,
  Renovate runs with `RENOVATE_BINARY_SOURCE=global` and can't update a Terraform lock file in this run; the CronJob still
  does that. The secrets are in a GitHub Environment so a PR's workflow can't read them: this job is the only secret
  holder on the ARC runners, and lint's pods still have none. One-time setup:
  - In **homelab**, create an Environment named `renovate` (Settings → Environments), set **Deployment branches and
    tags** to **Selected branches and tags** with only `main`, and no required reviewers. Add these **environment**
    secrets (not repository secrets): `RENOVATE_TOKEN` (a new fine-grained PAT named `renovate-on-publish`, for `jakerobb/homelab` only, with the CronJob
    token's repository permissions (Contents, Commit statuses, Issues, Pull requests and Workflows read/write; Dependabot alerts
    read) and an expiry. Separate from the CronJob's token (`renovate-cronjob`), which covers the app repos too, so
    that a leak from either place can be revoked without breaking the other) and `RENOVATE_GIT_PRIVATE_KEY` (the same key as the `renovate-signing-key` item, in its one-line
    `\n`-escaped form; the ruleset requires signed commits), plus `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` (a Docker
    Hub access token with read-only access to public repositories, so image lookups aren't anonymous and rate limited).
    The run fails if Renovate abandons the repository over a registry or host error. Keep the job at `LOG_LEVEL: info`: the logs are public.
  - In **restock-radar**, add the Actions secret `HOMELAB_DISPATCH_TOKEN`: a fine-grained PAT for `jakerobb/homelab` only,
    with **Actions: Read and write** and nothing else.
  - Rotate the three GitHub secrets with the other GitHub tokens (see [Secrets rotation](../docs/todo/ready/secrets-rotation-external-systems.md)).
  The other three Go apps don't have this yet.
- **GitHub token (one-time, manual):** Renovate needs a token that can push
  branches and open PRs against this repo. Create a **fine-grained personal
  access token** at GitHub → Settings → Developer settings → Fine-grained
  tokens, scoped to `jakerobb/homelab` plus the four Go app repos the CronJob
  also scans (`restock-radar`, `nut-relay`, `truenas-exporter`,
  `modbus-eth-controller`), with **Contents: Read and write** and **Pull
  requests: Read and write** repository permissions, plus **Workflows: Read
  and write** (the repos' workflows pin Actions by SHA, which Renovate updates)
  and **Commit statuses: Read and write** (Renovate sets a
  `renovate/stability-days` status on branches held by `minimumReleaseAge`; if
  it can't, it abandons the whole repo with "Repository has changed during
  renovation - aborting").
  Save it as the `token` field of the `renovate-github-token` item in the
  `homelab-k8s` 1Password vault; ESO syncs it (see "External Secrets
  Operator").
- **First run:** trigger it on demand instead of waiting for the next scheduled run —
  `kubectl create job --from=cronjob/renovate -n renovate renovate-manual-1`
  — then `kubectl logs -n renovate job/renovate-manual-1 -f`. Check the logs
  against current [Renovate docs](https://docs.renovatebot.com/) if
  `kubernetes`/`argocd` manager config keys have moved on again
  (`managerFilePatterns` itself replaced the older `fileMatch` at some point)
  or if it isn't picking up files you expected it to.

## metrics-server (decided and deployed 2026-09-17)

Cluster/node/pod live resource metrics via the Kubernetes Metrics API —
`kubectl top`. Deployed as
[`apps/metrics-server/`](apps/metrics-server/application.yaml), same
external-Helm-chart pattern as `cert-manager`/`external-dns`. Turns out this
alone does *not* populate OpenLens's own graphs/usage bars — those are
Prometheus-backed specifically (confirmed directly by OpenLens itself), so
[`kube-prometheus-stack`](#kube-prometheus-stack-decided-and-deployed-2026-09-17)
was added separately for that. This app only covers *live* Metrics-API
values (metrics-server keeps no history) either way.

- **`--kubelet-insecure-tls` set deliberately.** Talos's kubelet serving
  certs are self-signed per-node, not signed by the cluster CA (confirmed via
  `openssl s_client` against a control-plane node's :10250 — issuer is a
  per-node `talos-cp-N-ca`, not the cluster CA), so metrics-server can't
  verify them out of the box. The "proper" fix — `rotate-server-certificates`
  in Talos's kubelet config plus a CSR auto-approver
  ([`kubelet-csr-approver`](https://github.com/postfinance/kubelet-csr-approver),
  since Kubernetes doesn't auto-approve `kubelet-serving` CSRs) — was
  considered and skipped: that's a standing 2-replica controller
  (~128Mi/200m requested continuously, and its chart's default toleration
  would let it land on the control-plane nodes, which are the tighter of the
  two node classes at ~2.3-2.5Gi available on these 4GB Pi 5s) to approve on
  the order of 5 CSRs/year. TLS is still encrypted either way —
  `--kubelet-insecure-tls` only skips chain/hostname verification, a
  non-issue on this cluster's private LAN. Worth reconsidering only if
  another kubelet-scraping workload shows up that can't tolerate insecure
  TLS (most, like a future Prometheus's kubelet `ServiceMonitor`, ship
  `insecureSkipVerify: true` by default for exactly this reason) or if
  multiple such consumers make the standing approver cost worth it.
- **Namespace:** own `metrics-server` namespace (`CreateNamespace=true`),
  consistent with `cert-manager`/`external-dns`/etc. rather than
  `kube-system`.

## kube-prometheus-stack (decided and deployed 2026-09-17)

The other half of the metrics-server decision above: metrics-server only
gives current-instant values (`kubectl top`, OpenLens's Metrics API-backed
bits), but OpenLens's own visual metrics — the "Cluster" dashboard's
CPU/Memory graphs, and even the plain usage bars on the Nodes list — need a
Prometheus it can run PromQL queries against, confirmed directly by OpenLens
itself ("Metrics are not available due to missing or invalid Prometheus
configuration"). Deployed as
[`apps/kube-prometheus-stack/`](apps/kube-prometheus-stack/application.yaml),
chart `kube-prometheus-stack` from `prometheus-community`.

- **Grafana still disabled.** Today's actual goal is just feeding OpenLens,
  and the existing Compose-stack Grafana on the 16GB Pi already covers
  dashboarding until that workload migrates in (see
  [Compose workload migration](../docs/todo/done/compose-workload-migration.md)).
- **Alertmanager enabled 2026-09-20** (was disabled at initial deploy — no
  notification receiver was wired up yet, see git history for this section's
  original wording). Surfaced by a scheduled health check: Prometheus had
  real alerts firing silently for ~2 days (`TargetDown`/
  `KubeSchedulerInstanceUnreachable`/`KubeControllerManagerInstanceUnreachable`
  — see the metrics-bind-address fix in
  [`talos/README.md`](../talos/README.md#kube-scheduler--kube-controller-manager-metrics-bind-address-fixed-2026-09-20)
  for that one's own root cause) with nowhere to send them, confirmed by
  Prometheus's own `PrometheusNotConnectedToAlertmanagers` alert. Once
  [`ntfy`](apps/ntfy/application.yaml) actually landed in the cluster (see
  its own section below), the original blocker was gone.
  - **Routes through [`ntfy-alertmanager`](apps/ntfy-alertmanager/application.yaml),
    not a raw webhook straight to ntfy** — Alertmanager's `webhook_configs`
    always POSTs its own fixed JSON schema with no templating support, and
    ntfy's publish endpoint expects its own different JSON shape (or a
    plain-text body); pointed directly at each other, ntfy would just reject
    Alertmanager's payload. `ntfy-alertmanager` (xenrox, see
    [source](https://git.xenrox.net/~xenrox/ntfy-alertmanager)) is a small,
    purpose-built bridge for exactly this — maps alert labels
    (`severity` today) to ntfy priority/tags via its `scfg` config
    ([`manifests/ntfy-alertmanager/configmap.yaml`](../manifests/ntfy-alertmanager/configmap.yaml)).
    Publishes to ntfy's `homelab-alerts` topic — subscribe to
    `https://ntfy.jakerobb.org/homelab-alerts` (web/app) to actually receive
    these.
  - **Single replica, no HA gossip, 4h `repeat_interval`** — this is a
    best-effort home-notification path, not a paged on-call system; no need
    for Alertmanager's usual multi-replica dedup/gossip setup.
  - **`Watchdog` is the dead-man's-switch heartbeat**, not a notification —
    it's the chart's always-firing canary alert (proves the Prometheus→
    Alertmanager pipeline itself is alive). It goes to Healthchecks.io every
    5 minutes (see "Dead-man's-switch" below), not to ntfy, so it never
    spams a notification, and it stays visible in the Prometheus/
    Alertmanager UI for a manual check. (Until 2026-10-17 it was routed to
    a `null` receiver.)
  - **`KubeProxyDown`/the whole `kubeProxy` rule group disabled**
    (`defaultRules.rules.kubeProxy: false`, `kubeProxy.enabled: false`) — a
    permanent false positive on this cluster: Cilium runs in
    kube-proxy-replacement mode (see "Ingress: Gateway API" in
    [`talos/README.md`](../talos/README.md)), so there's no kube-proxy
    DaemonSet to ever be up or scrape. Found firing, unnoticed, since this
    chart was first deployed on 2026-09-17.
- **Namespace:** `monitoring`, breaking from this repo's usual one-app-one-
  namespace convention — this is the ecosystem-standard name, and what
  OpenLens's own "Prometheus Operator" auto-detect option looks for.
- **Storage:** `hexos-iscsi` (already the cluster default StorageClass, with
  `reclaimPolicy: Retain` — see [`democratic-csi`](apps/democratic-csi/application.yaml)),
  10Gi, 10-day retention. Deliberately modest — no VictoriaMetrics
  remote-write yet (see [Log and Metrics aggregation (SigNoz)](../docs/todo/done/log-and-metrics-aggregation-signoz.md)),
  so this is a bridge, not the long-term store.
- **Kubelet scrape TLS:** `insecureSkipVerify` is already the chart default
  for the kubelet `ServiceMonitor` — same call already made for
  metrics-server (self-signed per-node kubelet certs on Talos), nothing to
  override.
- **`serviceMonitorSelectorNilUsesHelmValues: false`** (and the Pod-
  monitor/rule equivalents) — the chart defaults to `true`, which restricts
  the operator to its own bundled ServiceMonitors. Set `false` for
  cluster-wide discovery, so a future app's own ServiceMonitor gets picked
  up automatically instead of silently ignored.
- **`serviceDiscoveryRole: EndpointSlice`** (added 2026-10-12, for etcd).
  Prometheus defaults to discovering ServiceMonitor targets through the
  `Endpoints` API, and ArgoCD's default `resource.exclusions` skip
  `Endpoints` entirely. So a Service without a selector, whose addresses
  come from a hand-written object, only works as an EndpointSlice, and
  Prometheus has to be told to read slices. Selector-based Services are
  unaffected (the core controllers write slices for them too). etcd is the
  case: Talos runs it as a host service, so the chart's etcd Service has no
  pods behind it. [`apps/kube-prometheus-stack/etcd-endpointslice.yaml`](apps/kube-prometheus-stack/etcd-endpointslice.yaml)
  lists the three control-plane IPs, matching `kubeEtcd.endpoints` in the
  Application. The chart renders an `Endpoints` object from that list too,
  which is never applied; leave it. Keep `kubeEtcd.enabled: true`: the chart
  only renders its etcd alert rules when it's on. How etcd exposes its
  metrics is in [`talos/README.md`](../talos/README.md#etcd-metrics).
  Symptom if this breaks: the Service shows no endpoints (Radar flags it)
  and Prometheus has no `kube-etcd` targets, while ArgoCD says Synced.
- **node-exporter tolerations:** the chart's default tolerations are empty,
  so its DaemonSet wouldn't otherwise run on the tainted control-plane
  nodes — added an explicit toleration for full-cluster host metrics
  coverage.
- **No exposure needed.** OpenLens talks to Prometheus through the
  Kubernetes API server's proxy subresource, the same path it uses for pod
  logs/exec — no HTTPRoute/Gateway/Authelia route required just for
  OpenLens to work. (A route for browsing the Prometheus UI directly is a
  separate, optional later addition.)
- **`monitoring` namespace gets a PodSecurity `privileged` override**
  (`syncPolicy.managedNamespaceMetadata.labels`). Talos's cluster-wide
  `PodSecurity` admission default enforces `baseline` on every namespace
  except `kube-system` (confirmed via `talosctl get admissioncontrolconfig`
  — this is a Talos default, not something this repo configured), which
  blocks node-exporter's `hostNetwork`/`hostPID`/`hostPath`/`hostPort`
  needs outright. First workload in this cluster to actually need
  host-level access, so nothing else had hit this default before.
  Overridden per-namespace rather than touching the cluster-wide
  exemptions list.
- **`crds.enabled: true`, applied server-side.** ArgoCD manages this chart's
  CRDs (changed 2026-10-02; they were installed by hand with `kubectl create`
  until then). 6 of the 10 CRDs (`Prometheus`, `Alertmanager`,
  `AlertmanagerConfig`, `ScrapeConfig`, `PrometheusAgent`, `ThanosRuler`) are
  600-900KB as authored, almost entirely OpenAPI schema. Client-side apply
  copies the whole manifest into the `last-applied-configuration` annotation
  and hits Kubernetes' 256KiB annotation cap (`metadata.annotations: Too
  long`). `ServerSideApply=true` avoids that by tracking ownership in
  `managedFields`. Two things are load-bearing, both found by a retest on
  2026-10-02 (ArgoCD v3.5.3, using a throwaway 900KB CRD under a fake API
  group; the real CRDs weren't touched):
  - `ServerSideApply=true` in the Application's `syncOptions`. Without it the
    sync fails with the annotation-too-long error. `Replace=true` isn't needed.
  - The `argocd.argoproj.io/compare-options: ServerSideDiff=true` annotation
    on the Application. Without it the CRDs sync but stay OutOfSync forever,
    because the client-side diff doesn't account for API-server defaulting.
    (An earlier attempt probably misread that OutOfSync as SSA not working.)
  Taking over CRDs created by `kubectl create` worked cleanly.
  **Consequence: CRD changes now ride along with `targetRevision` bumps; no
  manual re-apply.** (The hand-applied CRDs had drifted a patch release behind
  the chart: `operator.prometheus.io/version: 0.94.0` live against 0.94.1.)
  **Danger: this app has `prune: true`.** Removing the CRDs from the chart, or
  flipping `crds.enabled` back to `false`, would delete the CRDs and every
  Prometheus/Alertmanager/ServiceMonitor/PrometheusRule with them. Before ever
  going back to manual CRDs, annotate each live CRD with
  `argocd.argoproj.io/sync-options: Prune=false`, or turn off prune for the app.

### external-snapshotter CRDs (one-time, manual, and again on any schema-affecting upgrade)

`VolumeSnapshotClass`/`VolumeSnapshotContent`/`VolumeSnapshot`, installed
2026-09-19 so democratic-csi's controller stops spamming failed watches for
CRDs that didn't exist yet (see talos/README.md's health-check runbook).
These particular CRDs are small enough (well under the 256KiB annotation
limit above) that ArgoCD could technically manage them without hitting that
bug — but CRDs stay out of ArgoCD's hands here as a blanket rule, not a
case-by-case one, matching Helm's own convention. An `argocd/apps/
external-snapshotter` Application briefly existed on 2026-09-20 and was
removed for exactly this reason.

Manifests are vendored at
[`manifests/external-snapshotter/`](../manifests/external-snapshotter),
pulled from the [external-snapshotter](https://github.com/kubernetes-csi/external-snapshotter)
`client/config/crd/` directory at the release tag below:

```bash
kubectl create -f manifests/external-snapshotter/
```

Installed from `v8.6.0`. This only registers the CRDs — actually reconciling
a `VolumeSnapshot` into a `VolumeSnapshotContent` still needs the
snapshot-controller + validating webhook, not installed here (CRDs-only was
the actual ask; add the controller separately if snapshots are wanted for
real).

## ntfy (migrated from docker-compose, 2026-09-20)

Moved off rpi5-1's docker-compose stack into the cluster — the blocker noted
in the original kube-prometheus-stack Alertmanager decision ("revisit once
something like ntfy actually lands in the cluster") is what triggered this,
not the other way around. Deployed as
[`apps/ntfy/`](apps/ntfy/application.yaml), bare manifests (no official
chart) at [`manifests/ntfy/`](../manifests/ntfy/), same "bare Deployment"
call as searxng.

- **Config carried over as-is** from the pre-migration
  `docker/ntfy/conf/server.yml` on rpi5-1 (`base-url`, `upstream-base-url`)
  — see [`manifests/ntfy/configmap.yaml`](../manifests/ntfy/configmap.yaml).
  No `auth-file` was configured before, and none is configured now — this
  migration doesn't change ntfy's security posture, just where it runs (see
  the HTTPRoute's own comment for why it's deliberately *not* gated by
  Authelia's `ExternalAuth` filter, unlike searxng).
- **1Gi PVC** (`hexos-iscsi`) for the message cache (`cache.db`) so recent
  notification history survives a pod restart — the pre-migration cache.db
  was 258KB, so this is generous headroom, not a tight budget. The old
  compose service's cache/conf directories on rpi5-1 are **not** migrated
  into this PVC; ntfy's cache is short-lived by design (12h default
  retention) and not worth the extra migration step.
- **DNS gotcha, real and hit for the first time by this migration:**
  `ntfy.jakerobb.org` already existed as a Cloudflare DNS record from the
  pre-migration Caddy setup (`docker-compose/caddy/Caddyfile`, now removed),
  created outside external-dns and carrying no TXT ownership marker. Per
  external-dns's documented behavior (see "DNS + TLS" above — "won't adopt
  or delete Caddy's existing records just because a hostname collides"),
  syncing this app's `HTTPRoute` will **not** make external-dns take over or
  overwrite that record automatically. **Manual step required:** delete the
  existing `ntfy.jakerobb.org` A record in the Cloudflare dashboard once
  this app has synced, so external-dns creates its own owned record pointing
  at the Gateway's LB IP. Every previous app that moved from Caddy into the
  cluster (`home`, `search`, `argocd`) used a hostname Caddy never served,
  so this is the first time this specific collision has actually come up —
  worth checking for the same gotcha on the next Caddy→k8s migration.
- **`ntfy.lan` (the UniFi local-DNS entry Caddy used internally to reach the
  compose container on rpi5-1) is no longer needed by anything** once the
  Caddyfile block is gone — safe to delete outright, not repoint. Any
  device/integration that was talking to `ntfy.lan` directly (bypassing
  Caddy) rather than `ntfy.jakerobb.org` needs to be repointed by hand;
  nothing in this repo can enumerate those (Home Assistant's own notify
  config, for one, isn't tracked here).

## Headlamp (decided and deployed 2026-09-21)

Kubernetes GUI, replacing OpenLens (unmaintained upstream). Chosen over
FreeLens/Portainer/Rancher specifically for OIDC: it's the only one of the
four with free, native (non-proxy, non-paid-tier) OIDC login support, and
it's the official Kubernetes SIG-UI-recommended successor to the now-archived
Kubernetes Dashboard. Deployed as [`apps/headlamp/`](apps/headlamp/application.yaml),
bare manifests (no official chart — see the reasoning at the top of
[`manifests/headlamp/deployment.yaml`](../manifests/headlamp/deployment.yaml))
at [`manifests/headlamp/`](../manifests/headlamp/).

- **Auth: real OIDC, not Gateway forward-auth** — same call already made for
  ArgoCD (see "Authelia SSO" above), for the same reason: Headlamp supports
  OIDC login natively, so stacking Cilium's `ExternalAuth` filter in front
  would just mean logging into Authelia twice against the same IdP.
- **RBAC: per-user via OIDC, ServiceAccount read-only** (narrowed 2026-10-21;
  originally cluster-admin) — see the comment on
  [`manifests/headlamp/clusterrolebinding.yaml`](../manifests/headlamp/clusterrolebinding.yaml).
  Headlamp's ServiceAccount is bound to the built-in `view` role. Logged-in
  users' requests carry their own OIDC token, which kube-apiserver authorizes
  through the `oidc-admin` binding, so a compromised Headlamp pod no longer
  owns the cluster. If a feature breaks, it's still using the SA's token:
  add a small custom role rather than restoring cluster-admin.
- **Exposure:** `HTTPRoute` on `homelab-gateway`
  ([`manifests/headlamp/httproute.yaml`](../manifests/headlamp/httproute.yaml)),
  hostname `headlamp.jakerobb.org`, linked from Glance's `bookmarks`.
- **Secrets:** from 1Password via External Secrets Operator, like the rest.
  Two things need generating
  together — the plaintext client secret (goes in the k8s Secret Headlamp
  reads) and its pbkdf2-sha512 hash (goes in Authelia's client config, safe
  to commit since it's one-way, same as ArgoCD's own client above):

  ```bash
  docker run --rm authelia/authelia:4.39.28 authelia crypto hash generate pbkdf2 --variant sha512 --random
  ```

  This prints a `Random Password:` and a `Digest:` line. Paste the `Digest`
  value over the `CHANGEME-see-argocd/README.md#headlamp` placeholder in
  [`apps/authelia/application.yaml`](apps/authelia/application.yaml)'s
  `headlamp` client — safe to commit, it's a one-way hash. Put the
  `Random Password` in the `client-secret` field of the
  `headlamp-oidc-client-secret` item in the `homelab-k8s` 1Password vault,
  and nowhere else. Until both are done, Headlamp's pod runs fine but its
  OIDC login will fail (`invalid_client` from Authelia).

## Radar (deployed 2026-10-10)

[Radar](https://radarhq.io) (skyhook-io/radar, Apache 2.0) is a second
cluster UI beside Headlamp: topology, events, Helm releases, GitOps state,
audit checks. Added to compare against Headlamp; login confirmed working
2026-10-10. If it doesn't earn its keep, delete
[`apps/radar/`](apps/radar/application.yaml),
[`external-secrets-config/radar.yaml`](../manifests/external-secrets-config/radar.yaml),
[`network-policies/radar.yaml`](../manifests/network-policies/radar.yaml), the
Authelia client and the Glance bookmark if it doesn't earn its keep.

- **Official Helm chart, not bare manifests.** `skyhook-io.github.io/helm-charts`
  exists and was verified (`helm search repo`, 1.16.0). Unlike Headlamp's
  chart, `auth.oidc.existingSecret` is a documented, working path, so
  ESO-synced Secrets plug straight in. It also generates the `HTTPRoute`
  (`httpRoute.enabled`), so there's no `manifests/radar/` directory.
  Namespace comes from `CreateNamespace=true` (as SigNoz does).
- **Auth: native OIDC against Authelia**, `radar.jakerobb.org`, redirect
  `/auth/callback`, no Gateway forward-auth (same single-login reasoning as
  Headlamp and ArgoCD).
- **RBAC: per-user via impersonation, unlike Headlamp.** Radar's
  ServiceAccount only fills a shared informer cache; each user-initiated
  call impersonates the OIDC identity, and reads are filtered by
  `SubjectAccessReview`. The username is the ID token's `email` claim, the same
  one kube-apiserver trusts, so the existing `oidc-admin` ClusterRoleBinding
  ([`manifests/headlamp/clusterrolebinding-oidc-user.yaml`](../manifests/headlamp/clusterrolebinding-oidc-user.yaml))
  gives `jakerobb@gmail.com` cluster-admin through Radar with no new binding.
  The client uses the `email_identity` claims policy for that reason.
  **Cost:** the chart gives Radar's ServiceAccount `impersonate` on users and
  groups (it refuses `system:*` identities) and cluster-wide Secret read for
  the cache. Treat that token as privileged. It's the same trust level as
  Headlamp's cluster-admin ServiceAccount, just shaped differently.
- **Left off:** pod exec, port-forward and Helm writes (chart defaults).
  Turn them on under `rbac.*` in the Application if wanted.
- **Hubble:** the chart reads `hubble-relay-client-certs` for the traffic
  view, and the NetworkPolicy allows relay's 4245.

**Secrets and the Authelia hash (done 2026-10-10; kept for rebuilds).** The
`radar` client was first committed with a valid-format placeholder hash of a
discarded random value, so Authelia started but Radar's login would have
failed with `invalid_client` until the real hash replaced it. (An invalid
digest string, unlike a valid one, can stop Authelia from starting at all.)
Generate both values in a real terminal, never in chat:

```bash
docker run --rm authelia/authelia:4.39.28 authelia crypto hash generate pbkdf2 --variant sha512 --random
openssl rand -base64 32
```

1. Replace the `radar` client's `client_secret` in
   [`apps/authelia/application.yaml`](apps/authelia/application.yaml) with the
   `Digest:` value.
2. In the `homelab-k8s` 1Password vault, create a Secure Note `radar-auth`
   with concealed fields `client-secret` (the `Random Password:` value) and
   `auth-secret` (the `openssl` output).
3. After merge, ESO creates the Secret. The pod sits in
   `CreateContainerConfigError` until it exists (about two minutes on the first
   deploy, since `external-secrets-config` syncs after the chart) and then
   starts by itself, so no restart is needed.

**Verifying a rollout.** Radar's `/api/health` going 200 only proves the pod
is up. The real checks are the login itself (Authelia, then Radar, then
cluster data under your own identity) and `hubble observe -n radar --verdict
DROPPED` for anything the NetworkPolicy missed. An authorize request against
`auth.jakerobb.org/api/oidc/authorization?client_id=radar...` that gets past
client and redirect-URI validation confirms the Authelia client loaded
without needing a browser.

## External Secrets Operator (decided and deployed 2026-09-24)

Every Secret a cluster workload needs comes from 1Password through
[External Secrets Operator](https://external-secrets.io/) (ESO). This
replaced hand-applying SOPS files (`sops -d argocd/secrets/... | kubectl
apply -f -`), which ArgoCD had no way to do itself.

- **Why ESO + 1Password:** considered KSOPS (SOPS decryption inside
  ArgoCD's repo-server), sops-secrets-operator, Sealed Secrets, and running
  Vault/OpenBao. The SOPS-based options all need the age private key inside
  the cluster, and KSOPS also needs Kustomize. Vault is a stateful HA service
  with unsealing and its own bootstrap problem, which is too much for one
  user. 1Password already holds the age key, so it adds no new system to
  trust. The cluster gets a revocable, read-only token for one vault, and
  rotating a value is an edit in 1Password with no re-encrypting or
  committing.
- **Vault:** `homelab-k8s`, holding only what the cluster reads. A
  1Password service account (`homelab-external-secrets`) has `read_items` on
  that vault and nothing else, so a leaked token exposes nothing the cluster
  doesn't already have. Service accounts can't be granted Personal/Private
  vaults at all.
- **Item convention:** one Secure Note per Kubernetes Secret, titled after
  the Secret (the Cloudflare token is one item that feeds two namespaces).
  Each Secret key is a concealed field with the same label. Multi-line
  values (Authelia's users database and JWK) go in the note's own notes
  field instead, referenced as `<item>/notesPlain`.
- **Manifests:** the operator is [`apps/external-secrets/`](apps/external-secrets/application.yaml)
  (sync-wave -1). The `ClusterSecretStore` and every `ExternalSecret` are in
  [`manifests/external-secrets-config/`](../manifests/external-secrets-config/),
  one file per consuming app, synced by
  [`apps/external-secrets-config/`](apps/external-secrets-config/application.yaml)
  (wave 0). They're centralized because most consumers are Helm-only
  Applications with no `manifests/` directory of their own.
- **Refresh:** `refreshInterval: 24h` on every `ExternalSecret` (was `1h` until
  2026-10-02). The binding limit is 1Password's *daily* cap of 1,000 combined
  requests (Individual/Families; rolling 24h window, shared by every service
  account). The 1Password SDK provider costs more than one request per field,
  so hourly refreshes of 18 ExternalSecrets used about 1,000 a day. On
  2026-10-02 the store hit the cap at 03:04 EDT and every ExternalSecret
  failed with `rate limit exceeded` until 10:06, exactly 24h after the ESO pod
  started at 10:04 the day before (the restart re-reads everything at once).
  Failed retries (~150/hour) probably kept it pegged. Nothing broke, since the
  last synced Secrets stayed in place. Cost of the longer interval: a rotated
  value can take up to 24h to land, so force a sync (below) when it matters,
  and note that every ESO restart re-reads all ExternalSecrets in one burst.
- **1Password outages:** ESO copies values into ordinary Secrets in etcd, and
  pods read those, never 1Password. During an outage, running pods, restarts,
  reschedules and node reboots all keep working. Only new or changed values
  wait. A failed refresh leaves the existing Secret untouched, and
  `ExternalSecretNotSynced` fires after 30 minutes
  ([`prometheusrule.yaml`](../manifests/external-secrets-config/prometheusrule.yaml)).
- **Deleting an `ExternalSecret` deletes its Secret** (the default
  `creationPolicy: Owner`). Removing an entry from git, or a careless prune,
  takes the Secret with it. Putting it back recreates the Secret from
  1Password on the next sync.
- **Changes don't restart pods.** Anything reading a Secret through an env
  var (most of these) keeps the old value until the pod restarts. Restart
  the Deployment after rotating a value. Files mounted from a Secret update
  in place, but only apps that re-read them notice.
- **democratic-csi's driver config** is an ESO template: the whole file is in
  [`democratic-csi.yaml`](../manifests/external-secrets-config/democratic-csi.yaml),
  and only the TrueNAS API key comes from 1Password. Edit it there.

### Adding or rotating a secret

To rotate a value, edit the field in the `homelab-k8s` vault. To add one,
create a Secure Note there (one concealed field per Secret key) and add an
`ExternalSecret` to `manifests/external-secrets-config/<app>.yaml`. Either
way, sync now instead of waiting up to 24 hours (on rpi5-1):

```bash
kubectl -n <namespace> annotate externalsecret <name> force-sync=$(date +%s) --overwrite
```

Then restart whatever reads it, if it reads it through an env var.

### ESO bootstrap (one-time, manual)

Two things ESO can't do for itself. First, its CRDs, installed out-of-band
like every other chart's (see "External Secrets Operator CRDs" below).
Second, the service-account token, which lives SOPS-encrypted at
[`secrets/onepassword-service-account.sops.yaml`](secrets/onepassword-service-account.sops.yaml)
and is the only file left in `argocd/secrets/`. It was created by a one-shot
migration script (`scripts/migrate-to-1password.py`, removed after cutover
along with the old SOPS files it read; see git history).
To apply it (on the Mac, which has the age key):

```bash
sops -d argocd/secrets/onepassword-service-account.sops.yaml | ssh jakerobb@rpi5-1.lan kubectl apply -f -
```

To replace the token (lost, leaked, or expired), create a new service account
with the same vault access. Then save its token to that file with
`sops argocd/secrets/onepassword-service-account.sops.yaml`, re-apply, and
delete the old service account in 1Password.

### External Secrets Operator CRDs (one-time, manual, and again on every chart upgrade)

`installCRDs: false`, same blanket rule as the other charts: CRDs stay out
of ArgoCD's hands. Here it's also forced. `ClusterSecretStore` and
`SecretStore` are ~724KB each as rendered, because every provider's schema is
inlined, and that's far past the 256KiB annotation limit. ESO changes its
CRDs in most minor releases, so **re-apply on every `targetRevision` bump**
(on rpi5-1, with `<version>` from
[`apps/external-secrets/application.yaml`](apps/external-secrets/application.yaml)):

```bash
kubectl apply --server-side -f https://raw.githubusercontent.com/external-secrets/external-secrets/v<version>/deploy/crds/bundle.yaml
```

Server-side apply sidesteps the annotation limit, and unlike `kubectl
create`, it works for both the first install and upgrades.

## Bootstrap (one-time, manual)

From a machine with `helm`/`kubectl` pointed at the cluster
(`KUBECONFIG=~/.kube/config`, the default path — no need to export it):

Use the chart version in
[`apps/argocd/application.yaml`](apps/argocd/application.yaml)'s
`targetRevision` for `--version`, so the install matches what the Application
expects (Renovate bumps it there):

```bash
helm repo add argo https://argoproj.github.io/argo-helm
helm repo update argo
helm install argocd argo/argo-cd \
  --version <targetRevision from apps/argocd/application.yaml> \
  --namespace argocd --create-namespace \
  -f argocd/install/values.yaml
kubectl apply -f argocd/bootstrap/root-app.yaml
```

Get the initial admin password (rotate or replace with SSO later):

```bash
kubectl -n argocd get secret argocd-initial-admin-secret \
  -o jsonpath='{.data.password}' | base64 -d; echo
```

Once external-dns and cert-manager have synced and issued the wildcard cert
(see "DNS + TLS" above), browse to `https://argocd.jakerobb.org` and log in
as `admin`. Before that's up, `http://192.168.102.128` with a
`Host: argocd.jakerobb.org` header will hit the same backend over plain HTTP.

## Upgrading ArgoCD itself

ArgoCD manages its own chart through the
[`argocd` Application](apps/argocd/application.yaml), which reads
[`install/values.yaml`](install/values.yaml) through a `$values` ref (the same
file `helm install -f` used). A chart bump (a Renovate PR to `targetRevision`)
or a values change is therefore a normal PR. Sync policy is **manual**, like
Cilium's: a bad version can break the controller that's applying it, and
auto-sync would keep re-applying it.

The daily upgrade checker normally does all of this, with a saved way back (see "Reviewed merges" above). By hand:

1. Merge the PR. The root app picks up the change, and the
   `ArgoManualAppOutOfSync` alert reminds you if it sits unsynced.
2. Read what will change: `argocd app diff argocd --core` (the CLI is on
   rpi5-1, v3.5.5 in `/usr/local/bin`, a manual install; update it to match the
   server after an upgrade, since nothing tracks it).
3. Sync from the UI or `argocd app sync argocd --core`. If the controller
   restarts itself partway, the sync resumes. The chart's `redis-secret-init`
   Job runs as a hook each time.
4. Confirm: `argocd app get argocd --core`, pods Running at the new version.

`--core` talks to the Kubernetes API with the kubeconfig instead of logging in
to the server, but it reads the *current namespace* of the kubeconfig context
for `argocd-cm` and fails with `configmap "argocd-cm" not found` unless that's
`argocd`. Use a throwaway copy rather than changing your own:

```bash
kubectl config view --flatten > /tmp/argocd-core-kc && chmod 600 /tmp/argocd-core-kc
KUBECONFIG=/tmp/argocd-core-kc kubectl config set-context --current --namespace=argocd
export KUBECONFIG=/tmp/argocd-core-kc   # then the argocd --core commands above
```

If a bad version leaves ArgoCD unable to sync itself, recover from rpi5-1 with
the `helm install` command in "Bootstrap" above (same release name and values),
at the last good `targetRevision`; ArgoCD takes over again from the next sync.
**Not rehearsed since adoption.** No Helm release owns the live resources any
more, so Helm may refuse the install because they already exist; if it does,
`--take-ownership` (or deleting the broken Deployment/StatefulSet first) is the
likely way through. Worth rehearsing on a quiet day, or at least reading
`helm install --help`, before it's needed.

- **CRDs can't be pruned.** `install/values.yaml` sets `Prune=false` (with the
  chart's own `ServerSideApply=true`) on the chart's three CRDs. The
  `applicationsets` CRD is ~377KB, past the client-side-apply cap, so the
  Application also sets `ServerSideApply=true` and the
  `compare-options: ServerSideDiff=true` annotation (same as
  kube-prometheus-stack, above).
- **No finalizer.** Deleting the Application doesn't delete ArgoCD.
- **Don't `helm upgrade`.** Argo renders the chart with `helm template` and
  applies it. The old Helm release's Secrets (`sh.helm.release.v1.argocd.*`)
  were deleted at adoption, so `helm list -n argocd` is empty.
- **Adopted 2026-10-18.** A server-side diff before the sync showed only Argo's
  tracking annotation on each resource plus `Prune=false` on the CRDs. The sync
  restarted nothing, the app stayed Synced on a hard refresh, and
  `argocd-controller/Apply` now appears in the CRDs' managed fields.

## Readiness probes and a cluster-wide progress deadline (added 2026-10-18)

Merges deploy, and some of them are unattended, so a rollout that can't finish
has to be noticed in minutes, not ten. Two parts: a readiness probe on every
workload that can have one (so a new pod only replaces the old once it serves),
and a shorter `progressDeadlineSeconds` (how long a rollout may stall before the
Deployment turns Degraded, and so before ArgoCD's health, the `ArgoAppDegraded`
alert and the ntfy message notice).

- **Kubernetes has no cluster-wide setting for the deadline.** The API server
  hardcodes 600s. The only built-in way to change it is an admission policy, and
  this cluster (v1.37) serves `MutatingAdmissionPolicy` as GA, so nothing extra
  runs. [`manifests/admission-policies/default-progress-deadline.yaml`](../manifests/admission-policies/default-progress-deadline.yaml)
  (the [`admission-policies`](apps/admission-policies/application.yaml)
  Application) lowers it to **180s** for every Deployment that didn't set its
  own. Defaulting runs before admission, so the policy sees an unset field as
  600 and replaces it; an explicit 600 is indistinguishable and is replaced too.
- **Overrides.** Set `progressDeadlineSeconds` in the manifest (any value but
  600), or annotate the Deployment `jakerobb.org/progress-deadline-seconds: "<n>"`
  and the policy applies that value, always (even over an explicit field, and even
  after the policy already set one). The annotation is for Helm charts with no
  setting for the field that still let you annotate the Deployment: Cilium's
  `hubble.relay.annotations` does, and sets hubble-relay to 300s. It took about
  98s to become Ready the one time it was measured, during the Cilium sync that
  restarted every agent (the cause wasn't investigated), and it's rolled together
  with the agents.
- **How the values were chosen.** Start times measured on the live pods:
  scheduled to Ready took 1 to 55s for 48 of 49 Deployments, and 98s for
  hubble-relay. The very fast ones (2 to 4s: nut-exporter, truenas-exporter,
  modbus-controller, ntfy-alertmanager, searxng, unpoller, unbound, Glance,
  Headlamp) use 60s. Slow-but-healthy startups need more than 180s because of
  their own `startupProbe` budgets (period x failureThreshold) plus a restore
  init container and a pull: Home Assistant (5 minutes) uses 420,
  zigbee2mqtt and matter-server (2 minutes) 240, and Scrypted, InfluxDB and
  network-optimizer (3 minutes) 300. The rule is the startup budget plus 2
  minutes. Home Assistant's and Scrypted's budgets were 10 minutes, sized for the
  2026-10-01 cutover, and were cut the same day: over 10 days Home Assistant took
  25 to 55s to become Ready in each of three starts (253MB recorder database), and
  Scrypted 27s on its one recorded start. The 5 minutes still leaves room for a
  recorder schema migration after a major upgrade; if one restarts the pod without
  it ever becoming Ready, raise `failureThreshold` for that rollout. zigbee2mqtt,
  matter-server and InfluxDB had 5 minute budgets and were cut the same day (to 2, 2
  and 3 minutes): 9s and 19s to Ready on one recorded start each, no restarts in 10
  days, and InfluxDB (14GB, 131 shards) logs "Listening" 2s after it starts and is
  Ready about 10s after its container starts, so shards open lazily and the rest of
  a pod's 41s is the volume attach. The cases that aren't measured, a slow
  coordinator handshake and a WAL replay after an unclean stop, are what the
  remaining margin is for.
- **What it doesn't do.** It acts on CREATE and UPDATE, so an existing Deployment
  keeps 600 until its next change, which is usually the next image bump, the
  rollout that matters. Changing only the deadline restarts no pods. It covers
  Deployments only (a StatefulSet or DaemonSet has no such deadline), and it's
  `failurePolicy: Ignore`, so a broken policy can never block a create or update.
  A malformed annotation value fails safe (the deadline stays 600).
- **Tested** live on a labeled scratch namespace, with the policy bound only to
  it and everything deleted afterwards: unset gives 180, explicit values are kept,
  600 gives 180, the annotation applies (including on an object already set to
  180, and over an explicit field), a bad annotation leaves 600, an UPDATE to an
  existing 600 Deployment gives 180, and a server-side apply the way ArgoCD does
  it keeps 180. The test also found, and fixed, a flaw: the first version ignored
  an annotation added after the policy had already set 180.
- **Readiness probes added** (each endpoint checked on the live pod first, and
  none depends on anything external): `ntfy` (`/v1/health`), `ntfy-alertmanager`
  (`/health`; its `/` is 405), `searxng` (`/healthz`), `unpoller` (`/`; not the
  heavier `/metrics`), `network-optimizer` (`/api/health`, main container only),
  `influxdb` (`/health`), `nut-exporter` and `truenas-exporter` (their `/health`),
  and, through [`install/values.yaml`](install/values.yaml), ArgoCD's ApplicationSet
  controller, notifications controller and Redis (the chart's own probes; Redis's
  30s initial delay is cut to 5s). Argo's changes and the hubble-relay annotation
  take effect on the next Sync of the `argocd` and `cilium` Applications.
- **Not done, and why.** `cert-manager`'s controller and cainjector (the chart
  has no readiness setting for them), `external-secrets` (the chart can, but
  enabling it starts a health server and restarts ESO, and an ESO restart
  re-reads every 1Password item against the daily request limit, for little
  gain), the ARC controller (no probe settings in its chart), and workloads that
  are sidecars or DaemonSets with nothing to probe (config-reloaders, CSI
  registrars, the node-tuning DaemonSet, the docs builder, network-optimizer's
  speedtest sidecar). Not examined individually: democratic-csi's controllers,
  hubble-ui's backend and the SigNoz ClickHouse operator.

## Default `allowPrivilegeEscalation: false` (added 2026-10-19)

Radar's top finding was `privilegeEscalation`: 39 containers across 119 pods
left `allowPrivilegeEscalation` unset, which the runtime treats as allowed.
[`manifests/admission-policies/default-no-privilege-escalation.yaml`](../manifests/admission-policies/default-no-privilege-escalation.yaml)
(a `MutatingAdmissionPolicy`, in the same `admission-policies` Application as
the progress-deadline default) sets it to `false` on every Pod CREATE, for init
and regular containers that don't set it. It covers operator- and
chart-created Pods without editing their manifests.

- **Skipped automatically:** containers that set the field themselves, and
  `privileged` containers or ones adding `SYS_ADMIN`/`ALL` (the API server
  rejects `false` on those). Here that's Cilium's agent, envoy and init
  containers, and the democratic-csi node drivers.
- **Opt-out:** annotate the *Pod* (the workload's pod template, or a chart's
  `podAnnotations`) `radarhq.io/ignore-checks: privilegeEscalation`, Radar's own
  skip annotation, comma-separated for several checks. Putting it only on the
  Deployment silences Radar but not the policy, which only sees Pods.
  network-optimizer has it as a precaution: its ping/traceroute use `NET_RAW`
  and, if that's from file capabilities, `no_new_privs` would strip it.
- **Rollout:** CREATE only, so running Pods keep their current setting until they
  restart. If something breaks after a restart, check for a setuid binary, `sudo`
  or file capabilities, then annotate that Pod.
- **Workload specs (2026-10-20).** Radar reads the workload's pod template, not
  the mutated Pod, so the policy alone never clears its finding. Each chart that
  has a container-level `securityContext` value sets `allowPrivilegeEscalation:
  false` there (Authelia, ARC controller, local-path, node-exporter, SigNoz,
  its collector, k8s-infra, democratic-csi's driver). Where a chart has no
  setting (democratic-csi's sidecars and privileged node driver, the SigNoz
  ClickHouse operator, the collector's `check` init container), the workload
  carries `radarhq.io/ignore-checks: privilegeEscalation`; the policy still
  covers those Pods at runtime. The ClickHouse StatefulSet is operator-created
  from a chart template whose `securityContext` is pod-level and can't be
  annotated, so Radar will keep flagging it. network-optimizer's app container
  needs escalation (`/usr/bin/ping` has `cap_net_raw=ep`), so it's exempt; its
  speedtest sidecar sets `false` explicitly.
- **Service account tokens (2026-10-26).** Radar's `automountServiceAccountToken`
  check flags every pod that mounts one. Workloads that never call the API set
  `automountServiceAccountToken: false` (the bare manifests, ArgoCD's Redis,
  Alertmanager, cilium-envoy). The real API clients carry
  `radarhq.io/ignore-checks: automountServiceAccountToken` on the workload.
  Authelia, SigNoz's ZooKeeper and the SigNoz app never call the API either, but
  their charts have no setting, so they're annotated too. Still flagged, because
  nothing here can annotate or configure them: arc-controller and Radar (their
  charts only annotate pods), local-path-provisioner, CoreDNS (Talos-managed) and
  the ClickHouse StatefulSet. There's deliberately no admission policy for it:
  Radar reads the workload spec, so a default-false mutation wouldn't clear the
  finding, and any API client that missed its opt-out would silently lose API
  access.
- **Tested** by applying the policy briefly and server-side dry-running Pods:
  unset containers got `false`; explicit `true`, `privileged`, `SYS_ADMIN` and an
  annotated Pod were left alone.

## Deploy alerts (added 2026-10-16)

A merge to `main` is a deploy: every app here syncs automatically, Renovate's
PRs included (and may merge unattended), and CI can only check that manifests
render and validate. These alerts are the check on what ArgoCD then does.
Deployed as [`apps/deploy-alerts/`](apps/deploy-alerts/application.yaml) →
[`manifests/deploy-alerts/`](../manifests/deploy-alerts/).

- **ArgoCD had no metrics at all.** A failed sync, a Degraded app, a
  chart that wouldn't render, or the controller being down alerted nothing.
  [`argocd-podmonitor.yaml`](../manifests/deploy-alerts/argocd-podmonitor.yaml)
  scrapes every component that exposes a port named `metrics`. It's a
  PodMonitor, not ServiceMonitors, because the chart is installed by hand and
  creates no metrics Services; the pods expose the ports anyway, so enabling it
  needs no `helm upgrade`. The scrape job is `argocd/argocd`.
- **App alerts** ([`argocd-rules.yaml`](../manifests/deploy-alerts/argocd-rules.yaml)):
  `ArgoAppDegraded` (Degraded or Missing, 5m), `ArgoAppProgressingTooLong`
  (30m), `ArgoAppSyncUnknown` (the controller can't compare the app with Git:
  a missing chart version, a values file that breaks a template, a repo-server
  or GitHub failure; 10m), `ArgoAppSyncFailed` (a sync ended Failed or Error),
  and `ArgoAppOutOfSync` (30m, auto-synced apps only). Manual-sync apps (cilium)
  get `ArgoManualAppOutOfSync` after 15m instead: Git has a merged change that
  nobody has synced yet. The `autosync_enabled` label on `argocd_app_info`
  tells them apart.
- **ArgoCD itself:** `ArgoCDTargetDown`, `ArgoCDClusterDisconnected`, and
  `ArgoCDComponentMissing`, an `absent()` on the controller and repo-server,
  the two components a deploy can't happen without. It also fires if the
  PodMonitor stops matching, which would otherwise leave every other ArgoCD
  alert silent.
- **`PodCantStart`** ([`pod-startup-rules.yaml`](../manifests/deploy-alerts/pod-startup-rules.yaml)):
  ImagePullBackOff, ErrImagePull, InvalidImageName, CreateContainerConfigError
  or CreateContainerError for 5m. The stock rules take 15m to 1h
  (`KubePodNotReady`, `KubeContainerWaiting`) and still fire later as the
  backstop.
- **`ArgoAppSyncFailed` and new series.** The sync counter only exists from an
  app's first failure, and `increase()` reads a series that appears at 1 as
  no increase. The rule therefore also matches series that weren't there 15m
  ago, but only once ArgoCD's metrics are themselves 15m old; otherwise the
  first scrape after this shipped would have reported every past failure as new.
- **Tested** with `promtool test rules` while writing them (both
  `ArgoAppSyncFailed` paths, its resolve, and the absent() cases), but those
  tests aren't kept in the repo.

The alerting pipeline itself is watched by the dead-man's-switch below.

### Platform alerts (added 2026-10-18)

A review of what the cluster's own history showed the stock rules missing
found three blind spots, so the `deploy-alerts` Application also holds these.

- **Certificate expiry.** cert-manager wasn't scraped at all (no
  `certmanager_*` series in Prometheus), so nothing could warn that the wildcard
  certificate, the TLS for every app behind the Gateway, had failed to renew. It
  renews on 2026-11-12 (30 days before it expires on 2026-12-12), through
  Let's Encrypt and Cloudflare DNS-01 with a token from 1Password, and that
  renewal is the first real test of the path.
  [`cert-manager-podmonitor.yaml`](../manifests/deploy-alerts/cert-manager-podmonitor.yaml)
  scrapes the controller (a PodMonitor, so no cert-manager chart change or
  restart; `honorLabels: true`, because the first scrape showed Prometheus
  replacing each certificate's own `namespace` label with cert-manager's, which
  would have put `kubectl -n cert-manager` in every alert for a certificate that
  lives in `gateway-system`), and [`manifests/network-policies/cert-manager.yaml`](../manifests/network-policies/cert-manager.yaml)
  now lets Prometheus in on 9402. Rules in
  [`cert-manager-rules.yaml`](../manifests/deploy-alerts/cert-manager-rules.yaml):
  `CertificateRenewalOverdue` (6h past the scheduled renewal and still not
  renewed: the earliest warning, weeks before anything breaks),
  `CertificateExpiringSoon` (3 to 14 days), `CertificateExpiringVerySoon`
  (under 3 days, critical), `CertificateNotReady` (30m) and
  `CertManagerMetricsMissing` (no certificate metrics for 30m, which also catches
  the PodMonitor or the network policy breaking).
- **A container that restarts now and then.** `KubePodCrashLooping` only
  fires on a continuous crash loop, and it was firing for about 14 minutes in total
  across 10 days that included an 11 hour OOM loop and a 26 minute crash loop.
  `ContainerRestartingRepeatedly` fires on 3 restarts in 3 hours when the pod
  isn't in CrashLoopBackOff right now (that stays `KubePodCrashLooping`'s, so a
  real loop doesn't notify twice) and the container still exists. The existence
  check (`kube_pod_container_info`) was added 2026-10-19: `increase()` keeps a
  replaced pod's series for the whole window, so Radar's four startup crashes
  (Authelia unreachable during the Talos upgrade, so its OIDC check failed) kept
  the alert firing, and re-notifying every 4h, for hours after a healthy pod had
  replaced the crashed one. The check matches on pod name, not `uid`, on purpose:
  a StatefulSet's replacement keeps its predecessor's name, so that pod's restarts
  keep the alert up in case the replacement goes on restarting too. The window
  went from 6 hours to 3 on 2026-12-18, after Authelia's OOM kills re-notified
  four hours later, well after the fix had landed: an alert now clears before
  Alertmanager's 4-hour repeat re-sends it.
- **A CronJob that quietly stops.** `KubeJobFailed` reports a Job that failed;
  nothing noticed a schedule that was suspended, never fired or always failed.
  `CronJobNoRecentSuccess` (30 hours, for the daily ones: the Home Assistant,
  Scrypted and change-detection backups, descheduler, pv-janitor, promote-reminder and Renovate),
  `CronJobNoRecentSuccessFrequent` (1 hour, for eso-restarter's 5 minute
  schedule) and `CronJobNeverSucceeded`. Suspended CronJobs are exempt.
- **Checked** before shipping: the two workload rules replayed against the
  cluster's real 10 days of history. `ContainerRestartingRepeatedly` flags exactly
  two episodes, restock-radar on 2026-10-09 (five restarts in an hour from a wrong
  image digest, fixed in the next commit) and the SigNoz collector's OOM loop on
  2026-10-12, and nothing else. The CronJob rules would never have fired (daily
  jobs peaked at 24.1 hours against the 30 hour limit, eso-restarter at under 3
  minutes against 60). All nine rules pass `promtool` unit tests, including the
  cases that must stay quiet (a healthy certificate, a pod in CrashLoopBackOff, a
  suspended CronJob), and the operator's admission webhook accepted them in a
  server-side dry-run. The certificate rules can't be replayed (the data starts
  when the scrape does).

### Synthetic checks (added 2026-10-18)

Pod probes see pods. Nothing checked what a client sees: DNS, the Gateway, TLS and
Authelia. [`manifests/blackbox-exporter/`](../manifests/blackbox-exporter/) (the
[`blackbox-exporter`](apps/blackbox-exporter/application.yaml) Application, in the
`monitoring` namespace) runs prometheus/blackbox_exporter and three `Probe`
resources that Prometheus drives every 60s.

- **What's probed.** `gateway-routes`: all 27 hostnames behind the Gateway answer
  (DNS resolves, the certificate chain and name verify, and the status is a 200, a
  redirect or Authelia's 401; a 404 or 5xx fails). `service-health`: Authelia's
  `/api/health`, ArgoCD's `/healthz` and Home Assistant's `/manifest.json` must
  return 200, which also proves the backend behind the route. `ntfy-health`:
  `/v1/health` must return 200 with `"healthy":true`, since ntfy is the only way
  any alert reaches you. `otel.jakerobb.org` is left out on purpose: it answers 404
  on `/` by design.
- **Alerts** ([`prometheusrule.yaml`](../manifests/blackbox-exporter/prometheusrule.yaml)):
  `PublicRouteDown` (a check failing for 5m; Alertmanager groups by alertname and
  namespace, so a Gateway or Authelia outage that fails many routes is one
  notification); `PublicCertificateExpiring` (the certificate the Gateway
  *actually serves*, under 14 days: it checks that a renewed certificate reached
  the listener, and it's one alert, since every hostname shares the wildcard) and
  `PublicCertificateExpiringVerySoon` (under 3 days, critical);
  `SyntheticChecksMissing` (no probe results for 15m). The exporter's own scrape is
  covered by the stock `TargetDown`.
- **What it can't see.** It runs inside the cluster, so it doesn't test the path
  from another VLAN or the internet, and the hostnames resolve to a LAN address
  anyway. The Healthchecks.io heartbeat is the check from outside.
- **Adding an app:** add its hostname to the `gateway-routes` Probe in
  [`probes.yaml`](../manifests/blackbox-exporter/probes.yaml). The list is static,
  because a `Probe` can only discover Ingress objects, not HTTPRoutes.
- **It runs on the host network, on purpose.** As an ordinary pod it has to be
  covered by the namespace's default-deny, and Cilium's Gateway treats a pod with
  *any* egress policy as itself: it checks each backend's ingress policy against the
  exporter's own identity, and every backend that doesn't allow `monitoring` answers
  **403** (Hubble showed `http-request DROPPED` at the Gateway; `ntfy` alone passed,
  because its policy allows the `monitoring` namespace). The same image in a
  namespace with no policy got 200; with a policy holding nothing but the Gateway's
  address, 403 again; on the host network, 200 from all three workers, identical to
  a LAN client. So `hostNetwork: true` with `dnsPolicy: ClusterFirstWithHostNet`, which
  is what node-exporter does in this namespace (PodSecurity-privileged). Because the
  pod binds port 9115 on its node, the Deployment is `Recreate` (a surge pod on the
  same node would fail to bind). The cost: the port is open on whichever node it
  lands on, so any host on the Server VLAN can use `/probe` as an HTTP prober. Pod
  policy can't restrict a host-network pod, so there is no `blackbox-exporter`
  policy in `manifests/network-policies/monitoring.yaml`.
- **`http_gateway` doesn't accept 403.** The first version did (as "Authelia
  denying"), and so reported success for hosts the Gateway was rejecting. A 403 from
  the Gateway now fails the check.
- **Probes need the Prometheus selector.** Prometheus only selected Probes labelled
  `release: kube-prometheus-stack`, so the first version's three Probes sat unscraped
  until `SyntheticChecksMissing` went pending.
  `probeSelectorNilUsesHelmValues: false` in the kube-prometheus-stack values makes it
  match the other three selectors, which already select everything.
- **Tested.** The three modules against the live endpoints with the exporter image,
  including the cases that must fail (a missing route, a TLS name mismatch, a 404, a
  wrong body); the final config on host-network exporters on all three workers, where
  all 25 hostnames succeed with 403 not accepted, the four strict health checks pass, and
  the missing route, the 404 and the TLS-by-IP cases still fail; `promtool` unit tests of
  the four alerts (including that a 3 minute flap and a certificate under 3 days don't
  notify twice); a server-side dry-run that the Prometheus operator's webhook accepted.
  It found that Authelia answers the exporter with a 401, not the 302 a browser sees,
  which is why 401 is accepted. The first version was tested from a pod in a throwaway
  namespace with no policy, which is exactly the one situation that hides the 403
  problem; the real `monitoring` namespace showed it on the first probe after it shipped.

### Deploy notifications (added 2026-10-17)

The alerts above say what is broken; these say which sync and revision did it.
ArgoCD's notifications controller (already running, previously unconfigured)
POSTs to the in-cluster ntfy. Config is under `notifications:` in
[`install/values.yaml`](install/values.yaml), so it takes effect only after the
`argocd` Application is synced (see "Upgrading ArgoCD itself").

- **What you get.** `Sync failed: <app>` (a sync ended Failed or Error) and
  `Degraded: <app>`, priority 4, on the **`homelab-alerts`** topic, the one
  `ntfy-alertmanager` publishes to, so the cause lands next to the alert. The
  body is `<app> at <short SHA>` plus ArgoCD's message (cut at 800 characters;
  ntfy rejects bodies over 4 KB). Tapping the notification opens the GitHub
  commit; an "ArgoCD" button opens the app. Apps that come from a chart repo
  show the chart version instead of a SHA and link to ArgoCD instead of a
  commit. Multi-source apps (cilium, arc-runners) have no single revision, so they show `?`.
- **Delivery.** One `webhook` service, `ntfy`, posting ntfy's JSON publish
  format to `http://ntfy.ntfy.svc.cluster.local:8080`; the JSON body is what
  lets each template choose its own topic and priority (a webhook template
  can't set headers). Same in-cluster path as `ntfy-alertmanager`, off the
  Gateway/DNS/TLS chain. ntfy has no auth (see
  [`manifests/ntfy/httproute.yaml`](../manifests/ntfy/httproute.yaml)), so
  there is no credential and nothing in 1Password.
- **Subscriptions** are global (every Application, no per-app annotations to
  forget). The controller fires only when a trigger's condition becomes true,
  and `on-sync-failed` also uses `oncePer` the revision, so an app's ten
  automatic retries notify once rather than ten times.
- **Optional "deployed" message.** `on-sync-succeeded` and its template exist
  but aren't subscribed: they publish a priority-1 `Deployed: <app>` to a
  separate **`argocd-deploys`** topic, so merges don't bury the alerts. To
  turn it on, add `on-sync-succeeded` to `notifications.subscriptions` and
  subscribe to `https://ntfy.jakerobb.org/argocd-deploys`.
- **New-version message (restock-radar).** `New version deployed: restock-radar`
  with the image tag, priority 3, on the **`argocd-deploys`** topic (subscribe
  to `https://ntfy.jakerobb.org/argocd-deploys`). Unlike the global
  subscriptions it's opt-in per Application, via the annotation
  `notifications.argoproj.io/subscribe.on-image-deployed.ntfy: ""` on
  [`apps/restock-radar/application.yaml`](apps/restock-radar/application.yaml);
  add it to another app to get the same message. `on-image-deployed` fires when
  the app is Synced and Healthy and `status.summary.images[0]` differs from the
  last image it announced (`oncePer`), so config-only syncs and pod restarts
  are silent, and a rollout that never turns Healthy sends nothing (the
  degraded alert covers it). Expect one message the first time after enabling,
  since nothing has been announced yet. It looks at the first image only, so it
  suits single-image apps.
- **NetworkPolicy.** The chart's `argocd-notifications-controller` policy
  restricts ingress only, so egress is open; the one change needed was
  letting that pod into ntfy's :8080
  ([`manifests/ntfy/networkpolicy.yaml`](../manifests/ntfy/networkpolicy.yaml)).
- **Recipient name.** The subscription's recipient, and the `--recipient` of
  the test command below, is `ntfy`, the notifier's name. `webhook:ntfy` is
  wrong: a destination is `service[:recipient]`, and `webhook` isn't a service
  name here, so it fails with "notification service 'webhook' is not supported"
  when a trigger fires. (The first version of this config had it wrong and
  was caught by the test message on 2026-10-18.)
- **Check** after the sync: `kubectl -n argocd logs deploy/argocd-notifications-controller`
  shows a bad template or trigger at startup. The `Trigger '...' FAILED` lines
  there are normal; they mean the trigger's condition isn't met. To send a test
  message on demand, from rpi5-1 (the `argocd` CLI is installed there):
  `argocd admin notifications template notify deploy-failed <app> --recipient ntfy --namespace argocd`.
  It publishes a real "Sync failed: <app>" to `homelab-alerts`.
- **Tested** by rendering the three templates with Go's `text/template` and
  sprig (what the controller uses) against sample apps (this repo, chart
  repo, multi-source), checking each produces valid JSON; not yet run live.

### Dead-man's-switch (added 2026-10-17)

Alerting only reports problems while it works. If Prometheus, Alertmanager or
the cluster breaks, the result is silence, which looks like "all fine". Every
merge to `main` now deploys, including bumps of the monitoring stack, so that
needed a check from outside. The `Watchdog` alert fires permanently by
design; Alertmanager sends it to [Healthchecks.io](https://healthchecks.io)
every 5 minutes, and Healthchecks.io emails if the pings stop.

- **What it catches:** Prometheus or Alertmanager down or wedged (including a
  bad merge of kube-prometheus-stack), the cluster down, and the home
  internet or power down. It's the only alerting check that doesn't depend on
  the cluster.
- **What it doesn't:** `ntfy-alertmanager` or ntfy being down. Heartbeats go
  straight from Alertmanager to Healthchecks.io, past both, so a dead ntfy
  still leaves alerts undelivered without this noticing. Closing that would
  take a periodic test message through ntfy that something checks arrived.
- **Healthchecks.io check** (free plan, one of 20 checks; email is the only
  channel, since ntfy integration isn't on the free plan): period 10
  minutes, grace 10 minutes, so an outage is reported 10 to 20 minutes after
  the last ping, and one missed ping or a router reboot doesn't trigger it.
  For planned outages, pause the check only once Alertmanager has stopped:
  any ping un-pauses a Healthchecks.io check, so a pause made while
  Alertmanager still runs lasts at most 5 minutes (learned 2026-12-04).
  The check's description, which goes into the email, is:
  "Homelab alerting heartbeat missed. Alertmanager pings this check every 5
  minutes, from the always-firing Watchdog alert. The pings have stopped:
  Prometheus or Alertmanager is down or wedged, the cluster (power, network
  or internet) is down, or the path to hc-ping.com is blocked. ntfy alerts may
  be dead too. First checks from rpi5-1.lan: `kubectl -n monitoring get pods`,
  the Alertmanager pod's logs, and `kubectl -n argocd get applications`. A
  recent merge to main (a kube-prometheus-stack or ntfy bump) is the usual
  cause."
- **The ping URL is the secret** (anyone holding it can send a false
  "alive"), so it's in 1Password: item `healthchecks-watchdog`, field `url`,
  `homelab-k8s` vault. [`healthchecks-watchdog.yaml`](../manifests/external-secrets-config/healthchecks-watchdog.yaml)
  syncs it to a Secret of the same name in `monitoring`, which
  [`kube-prometheus-stack`](apps/kube-prometheus-stack/application.yaml)
  mounts through `alertmanagerSpec.secrets`; the receiver reads it with
  `url_file`, so it never appears in a manifest. Alertmanager's pod waits in
  ContainerCreating if the Secret doesn't exist yet (first deploy only; ESO
  keeps the last synced value afterwards). To rotate the URL, make a new check
  in Healthchecks.io and edit the item's field.
- **Route:** `Watchdog` goes to the `healthchecks` receiver with
  `repeat_interval: 5m` (Alertmanager re-sends at the first 1m
  `group_interval` flush after that). `send_resolved` is off. Everything else
  still goes to ntfy, and `InfoInhibitor` to `null`.
- **NetworkPolicy:** Alertmanager now reaches `hc-ping.com:443`
  ([`alertmanager-healthchecks`](../manifests/network-policies/monitoring.yaml),
  a FQDN policy like SigNoz's init egress). Without it the pings never leave
  the namespace.
- **Test it** by silencing `Watchdog` in the Alertmanager UI
  (`https://alertmanager.jakerobb.org`) for about 30 minutes: Healthchecks.io
  should mark the check down and email within 20 minutes of the last ping.
  Expire the silence and it recovers on the next ping. A silence suppresses the
  notification, so the heartbeat stops without touching anything else.
- **Checked** with `amtool check-config` and `amtool config routes test` at the
  cluster's Alertmanager version (Watchdog goes to `healthchecks`, other alerts
  to `ntfy`); not yet run live.

## SigNoz (decided and deployed 2026-09-22)

Cluster observability (logs/metrics/traces in one stack) — closes out
[Log and Metrics aggregation](../docs/todo/done/log-and-metrics-aggregation-signoz.md). Nothing
pins it to a node: its pods run on whichever workers have room, and every
stateful piece is on `hexos-iscsi`, so they can move without a data migration.

**Chart:** `signoz/signoz` from `https://charts.signoz.io`, at the
`targetRevision` in [`apps/signoz/application.yaml`](apps/signoz/application.yaml).
Check a new version's values (`helm show values`) before bumping it, since their
shape changes. Architecture is heavier
than older docs suggest: ClickHouse deploys via a bundled Altinity
`clickhouse-operator` (CRD-based `ClickHouseInstallation`), with ZooKeeper
still in the mix. PostgreSQL and Redpanda (a Kafka-style queue) are real
chart components but default **off** — redpanda alone defaults to 3
replicas × 7 CPU / 28GB RAM each, never enable without deliberately
revisiting the node's resource budget first.

**CRDs:** the operator comes from Altinity's chart and installs its own CRDs
through a PreSync hook, so there's no manual step. (Before chart 1.0.0 its 3
CRDs were applied by hand; see "Upgrading to chart 1.0.0" below.)

**Storage:** `global.storageClass: hexos-iscsi`, set again explicitly per
component (`clickhouse.persistence`, `zookeeper.persistence`,
`signoz.persistence`) rather than trusting only the global default — cheap
insurance, confirmed live via `helm template` that all three actually
resolve to `hexos-iscsi` before ever applying. ClickHouse PVC bumped to
`30Gi` (chart default `20Gi`).

**Storage validated before trusting it** (per the task's own requirement —
first real database-shaped, latency-sensitive small-random-I/O workload on
`hexos-iscsi`; everything else there today, like Authelia's SQLite file, is
much lighter): a throwaway `fio` 4K random read/write benchmark
(`iodepth=8`, `direct=1`) pinned to `talos-worker-mbp` via `nodeSelector`
against a fresh `hexos-iscsi` PVC —

```
READ:  IOPS=2997, BW=11.7MiB/s, avg latency=1.27ms, p99=2.8ms, p99.9=5.4ms
WRITE: IOPS=2988, BW=11.7MiB/s, avg latency=1.34ms, p99=3.2ms, p99.9=6.8ms
```

Good enough for ClickHouse's needs on a homelab-scale deployment — sub-2ms
average latency at ~3000 IOPS/direction, comparable to a reasonable
consumer SSD despite being network-attached iSCSI.

**Resource budget** (chart defaults are token-sized — 100m/200Mi requests,
*no limits at all* — fine for a toy install, not for real use):

| Component | Requests | Limits |
|---|---|---|
| ClickHouse | 500m / 6Gi | 2 / 12Gi |
| ZooKeeper | 100m / 512Mi | 500m / 1Gi |
| SigNoz core | 100m / 256Mi | 500m / 1Gi |
| otel-collector | 100m / 768Mi | 2 / 3Gi |

ClickHouse's 6Gi request is the one that limits which workers it fits on.

### Upgrading to chart 1.0.0

Chart 1.0.0 (SigNoz v0.152.0) is a breaking release; the
[upgrade guide](https://signoz.io/docs/operate/migration/upgrade-0-152/) and
[UPGRADING.md](https://github.com/SigNoz/charts/blob/main/charts/signoz/UPGRADING.md#100)
have the details. What this repo does about it, in `argocd/apps/signoz/application.yaml`:

- **Values moved.** `clickhouse.clickhouseOperator` is now top-level
  `altinity-clickhouse-operator` (only the Radar annotation moved, as
  `commonAnnotations`), `clickhouse.zookeeper` is top-level `zookeeper`,
  `signoz`/`otelCollector` `securityContext` is `containerSecurityContext`, and
  the collector's `custom*Probe` keys are now plain `livenessProbe` and
  `readinessProbe` (with `httpGet: null`, in
  [`helm-values/signoz-nulls.yaml`](helm-values/signoz-nulls.yaml), a
  `valueFiles` entry from a second git source: the API server prunes nulls from
  `valuesObject`, and Argo merges `values` into it, so a null in either never
  reaches Helm, and the chart's default `httpGet` would sit beside our
  `tcpSocket`). `helm template` fails loudly on most moved keys, so CI's
  render step catches a missed one.
- **ZooKeeper is kept on purpose.** The chart's new default is ClickHouse
  Keeper. Syncing on that default would start ClickHouse on an empty
  coordination store and make the replicated tables read-only, so the app sets
  `keeper.enabled: false` and `zookeeper.enabled: true`. Moving to Keeper is a
  separate step, after the upgrade is verified (the guide's "Migrate ZooKeeper
  to ClickHouse Keeper"). There is no rollback to 0.151 after that move.
- **No PostgreSQL dump is needed.** The bundled PostgreSQL is off; SigNoz
  uses its SQLite PVC (`signoz-db-signoz-0`).
- **Argo runs the hooks as PreSync.** `signoz-clickhouse-operator-upgrade`
  deletes the old operator Deployment (its selector changed), and
  `...-crd-install` applies the four CRDs (adding the Keeper CRD) with
  server-side apply. Nothing to do by hand. The schema migrator Job is now
  `signoz-telemetrystore-migrator-1`; delete the leftover
  `signoz-telemetrystore-migrator` Job and ServiceAccount afterwards.

**Rollout:** ClickHouse, ZooKeeper and SigNoz restart once, and the UI,
queries and ingestion stop until ClickHouse is back (a few minutes; the
udf init container downloads from GitHub, which the CiliumNetworkPolicy
allows). Pick a quiet window, then:

1. Snapshot the PVCs first: `ssh truenas-ops` and
   `sudo zfs snapshot <zvol>@pre-signoz-1.0` for the ClickHouse, ZooKeeper
   and SigNoz zvols (find them with `zfs list -t volume | grep <pvc-id>`).
2. Merge, then sync the `signoz` Application (it is automated, so merging is
   the sync; refresh the root app first if Argo hasn't noticed).
3. Verify: `kubectl -n signoz get pods,jobs`, the ClickHouseInstallation is
   `Completed` (`kubectl -n signoz get chi`), Keeper is still off and ZooKeeper
   is in use (`kubectl -n signoz get chi -o jsonpath='{.items[0].spec.configuration.zookeeper}'`),
   `signoz-clickhouse-operator` runs operator 0.27.4, the SigNoz UI loads with
   existing dashboards and alerts, and new logs arrive (the upgrade-checker's
   ClickHouse query for Vector's sources).

### Gotcha: nothing works until first-run signup is completed

The otel-collector's baked-in `ConfigMap` is only a *bootstrap* config — the
real running pipeline is activated dynamically via OpAmp, which requires an
org to exist. Every agent-registration attempt fails
(`"cannot create agent without orgId"`, logged repeatedly by `signoz-0`)
until SigNoz's own first-run signup (creating the initial admin
account/org) is completed through its web UI. Until that happens, the
collector's extensions/healthcheck report `ready` — looking healthy — while
literally zero receivers/exporters/pipelines are actually running, silently
dropping everything. Completed via `kubectl port-forward svc/signoz
8080:8080` and the signup form at `/`; the admin credential is stored in
Jake's own 1Password vault as "SigNoz admin (homelab)" (not the cluster's
`homelab-k8s` vault: no pod consumes it, since SigNoz keeps its own users
in ClickHouse). A `ConfigMap` change also
doesn't hot-reload into the collector Deployment — `kubectl rollout
restart` is needed after any `otelCollector.config` edit for it to actually
take effect.

### Metrics: federation, not remote_write (task assumption corrected)

The task's original plan assumed SigNoz accepts Prometheus `remote_write`
directly. **Confirmed false** — checked rather than configured blind:
this chart's otel-collector metrics pipeline only takes an `otlp` receiver
by default (no `prometheusremotewrite` receiver anywhere), and a SigNoz
maintainer directly confirmed "No" to both a remote_write endpoint and
direct Prometheus scraping
([SigNoz/signoz#9489](https://github.com/SigNoz/signoz/discussions/9489)) —
SigNoz wants OTLP, with Prometheus-format metrics going through an OTel
Collector `prometheus` receiver first.

Fix: `otelCollector.config` in
[`apps/signoz/application.yaml`](apps/signoz/application.yaml) adds a real
`prometheus` receiver scraping `kube-prometheus-stack`'s Prometheus via its
`/federate` endpoint — `kube-prometheus-stack` itself is completely
untouched, SigNoz just becomes another read-only consumer of the same data.
(Considered and rejected: switching `kube-prometheus-stack`'s Prometheus to
Agent mode — it only *outputs* via remote_write, so it wouldn't have solved
the receiving-side gap either, and Agent mode drops local storage/rule
evaluation entirely, which the existing Alertmanager/ntfy alerting depends
on. Federation leaves that completely undisturbed.)

**Second gotcha, found live:** a catch-all `match[]={__name__=~".+"}`
silently returns **zero bytes** (`HTTP 200`, empty body) against this
Prometheus's `/federate` endpoint — confirmed via direct `curl` from inside
the cluster. Prometheus's own docs discourage replicating the whole dataset
via federation anyway. Fixed with curated per-job selectors matching
exactly what the task asked for:
```
match[]:
  - '{job="kube-state-metrics"}'
  - '{job="node-exporter"}'
  - '{job="kube-scheduler"}'
  - '{job="kube-controller-manager"}'
  - 'up'
```
**Label renaming (found 2026-10-12 building the etcd dashboard).**
SigNoz's Prometheus receiver rewrites the federated series' labels into
OpenTelemetry names: `job` becomes `service.name`, `instance` becomes
`service.instance.id`, and the bare address and port become `server.address`
and `server.port`. Other labels (`le`, `namespace`, `service`, `grpc_code`,
and so on) keep their names. A PromQL panel written as `{job="..."}` or
`by (instance)` matches nothing and shows "No data", even though the
series are there. Dotted names need quoting in PromQL: `by ("server.address")`
or `{"service.name"="kube-etcd"}`. Check a series' real labels with
`SELECT DISTINCT labels FROM signoz_metrics.distributed_time_series_v4
WHERE metric_name = '...'` in ClickHouse. `terraform/signoz/dashboard-etcd.tf`
selects on the unrenamed `service` label to dodge this.

Deliberately **excludes** `kubelet`/cadvisor and `apiserver` — confirmed
live that including `kubelet` alone balloons a single scrape from 11.6MB to
67MB, from per-container-per-node cardinality that isn't part of what was
actually requested. `scrape_interval: 60s` (not the receiver's usual `30s`)
given the payload size. Verified end-to-end: `kube_pod_info`,
`node_cpu_seconds_total`, `up`, `node_memory_MemAvailable_bytes`,
`kube_deployment_status_replicas` all present in
`signoz_metrics.distributed_time_series_v4` after a scrape cycle.

### Logs + host metrics: signoz/k8s-infra, not the main chart

The main `signoz` chart has no DaemonSet of its own and doesn't tail
container logs at all — confirmed by rendering it (`kind: DaemonSet`
appears zero times). SigNoz's actual answer is a separate chart,
`signoz/k8s-infra` (0.17.1,
[`apps/signoz-k8s-infra/application.yaml`](apps/signoz-k8s-infra/application.yaml)),
deployed into the same `signoz` namespace as its own `Application` (same
pattern as `cert-manager-config` sharing `cert-manager`'s namespace) — a
DaemonSet (`otelAgent`) tailing `/var/log/pods/*/*/*.log` by default plus a
small cluster-level `Deployment` (`otelDeployment`) for K8s object/event
metrics. This is the piece that actually closes the "ship pod and node
logs" half of [Log and Metrics aggregation](../docs/todo/done/log-and-metrics-aggregation-signoz.md), not just the metrics side. Runs on all 6
nodes including the tainted arm64 Pi5 control planes (default tolerations
`- operator: Exists`, confirmed multi-arch image support live).

**Same PodSecurity gap `kube-prometheus-stack`'s `node-exporter` hit
first:** `otelAgent`'s hostPath mounts + hostPorts violate Talos's
cluster-wide `baseline` PodSecurity default (every namespace except
`kube-system`). Fixed identically — `managedNamespaceMetadata` on the main
`signoz` app (which owns the shared namespace via `CreateNamespace=true`):
```yaml
managedNamespaceMetadata:
  labels:
    pod-security.kubernetes.io/enforce: privileged
    pod-security.kubernetes.io/audit: privileged
    pod-security.kubernetes.io/warn: privileged
```
**Gotcha:** the DaemonSet controller doesn't proactively retry
`FailedCreate` pods once the namespace is relabeled — it sat at
`CURRENT: 0` indefinitely even minutes after the fix. `kubectl rollout
restart daemonset` forced an immediate retry, which then succeeded cleanly.

**Gotcha, `k8s-infra`'s own OTLP exporter:** the chart's default is the
`otlphttp` exporter (`presets.otlphttpExporter.enabled: true`), not `otlp`
(grpc) — pointing `otelCollectorEndpoint` at `<host>:4317` (the grpc port,
bare `host:port`) against the *HTTP* exporter fails outright
(`"unsupported protocol scheme"`, since there's no `http://` prefix and the
wrong port besides). Fixed by explicitly switching to the grpc exporter
(`presets.otlpExporter.enabled: true`, `presets.otlphttpExporter.enabled:
false`) rather than prefixing `http://` and pointing at `4318` — one fewer
moving part, matches `signoz-otel-collector`'s plain `otlp.protocols.grpc`
endpoint.

**Done (2026-09-22): rpi5-1's own Compose-host logs, dual-shipped.** Vector
(`docker-compose/vector/vector.yaml`) now sends every source (`docker`,
UniFi CEF syslog, journald) to both VictoriaLogs (unchanged, kept as the
proven fallback during SigNoz's trial period — same "don't tear down until
it's earned it" call as Alertmanager) and SigNoz's OTel Collector. (Since
2026-10-01 SigNoz is the only destination; VictoriaLogs was retired.)

- **Ingestion path:** a second, dedicated `HTTPRoute`
  ([`apps/signoz/httproute-otel.yaml`](apps/signoz/httproute-otel.yaml)),
  `otel.jakerobb.org`, deliberately separate from the UI's
  Authelia-gated route — an interactive login filter would just break
  Vector's plain OTLP/HTTP POSTs, and mixing an authenticated human route
  with an unauthenticated machine one under the same hostname is easy to
  get wrong later. Same trust model as everything else on this Gateway (LB
  pool IP is LAN-only regardless of the public DNS record).
- **Gotcha, real leftover DNS:** `otel.jakerobb.org` already existed as a
  stale Cloudflare CNAME (`→ caddy.lan → rpi5-1.lan`) from the old Caddy
  setup, predating this repo's Compose capture. external-dns still created
  the new `A` record cleanly (Cloudflare allowed the replacement), but
  rpi5-1's own Unbound resolver kept serving the old cached CNAME chain
  until manually flushed (`unbound-control flush otel.jakerobb.org` +
  the two names in the chain) — worth checking for on any future
  Compose→cluster hostname reuse, same as the TXT-ownership gotcha in
  `docs/adding-an-app.md` §3.
- **Gotcha, the `otlp` codec is a passthrough, not a converter:** Vector's
  `opentelemetry` sink refused every event
  (`"Log event does not contain OTLP top-level fields"`) until a `remap`
  transform ahead of it built the actual
  `resourceLogs`/`scopeLogs`/`logRecords` structure by hand — the codec
  only serializes events already shaped that way (e.g. from Vector's own
  `opentelemetry` *source*), it doesn't wrap arbitrary log fields into
  OTLP on its own. One transform per source
  (`docker_otlp`/`unifi_otlp`/`pi_journal_otlp`), each building a minimal
  but valid envelope (timestamp, message body, a handful of attributes
  matching what VictoriaLogs's `_stream_fields` already considered
  important per source) rather than dumping every raw field generically.
- **Gotcha — `to_string(.missing) ??  fallback` doesn't fall through:** UniFi log bodies were landing
  completely empty despite `.message` genuinely having real content one
  field over. Root cause, confirmed via `vector vrl`: VRL's `to_string()`
  returns `""` for a field that doesn't exist at all — **no error** — so
  `to_string(.msg) ?? to_string(.message) ?? to_string(.name)` locks onto
  the first field's empty string and never tries the rest; `??` only ever
  catches genuine errors, and an absent field apparently isn't one for this
  function. Fixed by checking emptiness explicitly
  (`if body == "" { body = to_string(.message) ?? "" }`) instead of
  chaining on error-fallthrough. Same session also caught `docker_otlp`
  tagging every log with the *container's* own hostname (Docker defaults
  that to its short container ID) instead of the host machine — the
  `docker_logs` source's `.host` field was never actually absent, just
  wrong, so the same `?? "rpi5-1"` pattern silently never triggered there
  either. Fixed by hardcoding `"rpi5-1"` outright, same as the other two
  sources already did.
- Verified end-to-end, post-fix: real UniFi message bodies
  (`kernel: [DHCP-SM]...`, `mcad[...]: wireless_agg_stats...`) landing
  correctly, and docker logs consistently tagged `host.name = 'rpi5-1'`
  with zero stray container-ID hostnames across a tight (15s) fresh
  window in `signoz_logs.distributed_logs_v2`.

### Exposure: Gateway + Authelia forward-auth

`signoz.jakerobb.org` via the shared `homelab-gateway`
([`apps/signoz/httproute.yaml`](apps/signoz/httproute.yaml) — sits beside
`application.yaml` rather than under a `manifests/signoz/` dir, since
`signoz` itself sources entirely from the external chart; same "small
resource tightly coupled to its parent app" exception as
`apps/authelia/referencegrant.yaml`, picked up by root's own recursive
directory scan). Gated by Authelia's `ExternalAuth` forward-auth filter
(same pattern as `searxng`), **not** native OIDC — SigNoz Community
Edition's OIDC support is enterprise/cloud-only (checked against SigNoz's
own docs/changelog before assuming otherwise). Needs the matching
`access_control` rule (`apps/authelia/application.yaml`) and
`ReferenceGrant` entry (`apps/authelia/referencegrant.yaml`) — both added.

One exception (2026-09-27): `/api/v2/dashboards` skips Authelia, so
[`terraform/signoz`](../terraform/signoz/README.md) can manage dashboards
with a service-account API key. SigNoz checks the key or session itself on
every route under that path. Only that path is open, since opening all of
`/api/` would put SigNoz's own password login in front of the LAN without
Authelia's 2FA.

### ClickHouse CPU tuning (2026-09-23)

**Symptom:** ClickHouse (`chi-signoz-clickhouse-cluster-0-0-0`) sat at a
steady ~1.7–1.9 cores in `kubectl top`, right at its 2-core limit, putting
`talos-worker-mbp` at ~46–50% CPU for a homelab-sized ingest volume.
(Separately, an SELinux audit flood on the same volume turned out *not* to
be the cause; see `talos/README.md` "SELinux labels on iSCSI volumes".)

**Result** (10-minute windows, from ClickHouse's own `system.metric_log`,
`query_log` and `part_log`, plus `kubectl top`):

| | Before | After |
|---|---|---|
| ClickHouse pod CPU (`kubectl top`) | 1.7–1.9 cores | 0.32–0.41 cores |
| `talos-worker-mbp` node CPU | 2.74 cores (46%) | 1.16 cores (19%) |
| ClickHouse self-reported CPU (`OSCPUVirtualTimeMicroseconds`) | 1.13 cores | 0.19 cores |
| MergeMutate thread CPU (sampled from `/proc/<pid>/task/*/stat`) | 1.48 cores | 0.06 cores |
| Failed merges on `system.metric_log` | ~120 (7,169/hour) | 0 |
| INSERT queries | 8,447 | 1,254 |
| New parts, `logs_v2` / `tag_attributes_v2` / `samples_v4` | 595 / 600 / 146 | 60 / 60 / 59 |
| Merge CPU, `logs_v2` | ~86 CPU-s | ~8 CPU-s |
| INSERT CPU (all tables) | ~46 CPU-s | ~9 CPU-s |
| `system.trace_log` rows written | 1.23M | 0 (table removed) |

Three separate problems, found in this order:

1. **ClickHouse profiling itself.** The chart enables `trace_log` (plus
   `zookeeper_log`, `processors_profile_log` and `query_thread_log`), and
   ClickHouse 25.x's global profiler samples every thread every 10s. Across
   a 512-thread background schedule pool, plus merge memory-profiler stack
   traces, that came to ~2,000 trace rows/sec. `trace_log` had grown to
   **3.16 GiB / 114M rows**, bigger than all the real SigNoz data combined
   (~350 MiB), and merging it cost ~88 CPU-s per 10 minutes.
2. **No batching on ingest.** The chart's otel-collector `batch` processor is
   `send_batch_size: 50000, timeout: 1s`. Homelab volume never gets near
   50k, so it flushed every second: one INSERT/sec into each of `logs_v2`,
   `tag_attributes_v2`, the resource/key tables, metadata, and so on. Each
   INSERT is a new part, and `logs_v2`'s skip indexes make its merges
   expensive.
3. **The actual bulk of the CPU: a `system.metric_log` merge failure loop.**
   Fixing 1 and 2 only moved ClickHouse's own number from 1.13 to 0.93
   cores. Per-thread `/proc` sampling then showed the MergeMutate threads
   alone at ~1.5 cores, far more than `part_log`'s successful-merge
   accounting explained. The cause: `metric_log` has **~1,550 columns** and
   small row counts, so ClickHouse chose *horizontal* merges, which buffer
   every column of every source part at once. Merging 8–14 parts wanted
   more than the 5.4 GiB server memory cap, so every attempt died with
   `MEMORY_LIMIT_EXCEEDED` (error 241) after doing most of the work, then
   retried: about 2 failures/sec, 67k in total, going back to 2026-09-22
   19:01, i.e. essentially since SigNoz was deployed. The only visible trace
   was `part_log` rows with `error = 241`, which is worth checking first if
   ClickHouse CPU looks high again:
   ```sql
   SELECT table, error, count() FROM system.part_log
   WHERE event_time > now() - INTERVAL 1 HOUR AND error != 0 GROUP BY ALL
   ```
   (Error 389, "part was deduplicated", also shows up there for
   `tag_attributes_v2`. That's normal insert deduplication, not a failure.)

**Fix** (all in [`apps/signoz/application.yaml`](apps/signoz/application.yaml)):
- `clickhouse.files."config.d/zz-homelab-tuning.xml"`:
  - global profiler off
  - `trace_log`, `zookeeper_log`, `processors_profile_log` and
    `query_thread_log` removed (`remove="1"`)
  - `metric_log` redefined with the operator's same engine/TTL/flush plus
    `SETTINGS vertical_merge_algorithm_min_rows_to_activate = 1,
    vertical_merge_algorithm_min_columns_to_activate = 1`, forcing vertical
    (column-at-a-time) merges

  The `zz-` prefix sorts it after the operator's `01-clickhouse-*.xml`
  system-log definitions, so it wins. `query_log`, `part_log`,
  `metric_log`, `text_log`, `error_log` and `asynchronous_metric_log` are
  kept: they're cheap and are exactly what this diagnosis ran on.
- `clickhouse.profiles`: per-query profilers off and
  `log_processors_profiles: 0` for the `default` profile, which the
  collector's `admin` user also uses.
- `otelCollector.config.processors.batch.timeout: 10s`: ~10x fewer
  inserts/parts. Logs can take up to 10s longer to appear in SigNoz.
- **Not done: `async_insert`.** Collector-side batching already gets
  "fewer, bigger inserts" without a second buffering layer with its own
  flush and durability semantics.
- **Not done: `metric_log`'s `<schema_type>transposed</schema_type>`**
  (ClickHouse 25.x's narrow metric/value layout). It would also fix the wide
  merges, but it's a bigger change than the merge setting, and the setting
  was enough.

The metric_log fix was verified live first with `ALTER TABLE
system.metric_log MODIFY SETTING ...` (same two settings) before being put
in config. When ClickHouse sees a system log table whose definition doesn't
match config, it renames the old one to `metric_log_0` and creates a new
one. That happened on 2026-09-23; `metric_log_0` held only 09-22 to 09-23
data and was dropped by hand on 2026-09-27.

**Follow-up (2026-11-08).** The 1:23am and 6:23am `[No data] Packet loss`
false alerts (Telegraf's samples were fine, 0% loss throughout) traced back
to the same 241 errors: `metric_log` merges of the old 10-05/10-07 parts
were still peaking around 6.2 GiB and, with normal load, kept hitting the
7.2 GiB cap, which also killed inserts into `time_series_v4` and so left the
rule's PromQL query with no series to match (the same mechanism as
2026-10-22). Changes: ClickHouse limit 8Gi -> 12Gi (cap 10.8 GiB; request
2Gi -> 6Gi), and `metric_log` TTL 30 -> 14 days. `metric_log` is kept on
purpose: it's the record of ClickHouse's own memory and merge behaviour.
Because the engine string changed, expect ClickHouse to rename the old table
to `metric_log_N` on the restart. Check with
`SELECT name FROM system.tables WHERE database = 'system' AND name LIKE 'metric_log%'`,
and drop the renamed one once the new table is merging cleanly (its history
goes with it).

**Why 10-05 and 10-07 got stuck (found 2026-11-08).** The failures started at
exactly 00:00 UTC on 2026-11-04, 30 days after the 10-05 partition: every one
was a `TTLDropMerge` (`part_log.merge_reason`) emptying an expired day. Those
merges always use the Horizontal algorithm, so the vertical-merge settings
above never applied, and rewriting 2-4 parts of ~1,550 columns to produce zero
rows peaked at ~6.3 GiB against the 7.2 GiB cap. 10-04 squeaked through on
11-03; 10-05 failed 341k times over 4.5 days, 10-06 cleared after 40 minutes,
10-07 failed 225k times, and the stuck merges also crowded out other tables'
merges. Fixed by raising the cap (above) and, durably, by adding
`ttl_only_drop_parts = 1` to the `metric_log` engine settings, so an expired
day's parts are dropped outright with no merge. That is safe here because the
table is `PARTITION BY event_date` with the TTL on `event_date`, so a whole
part expires at once. Changing the engine string renames the table to
`metric_log_N` again on the restart (same check and cleanup as above).
Verify by watching `part_log` for `merge_reason = 'TTLDropMerge'` rows after
00:00 UTC; there should be none for `metric_log`.

The old `system.trace_log` and `system.zookeeper_log` (~4 GiB together)
were dropped by hand, since removing a system log from config doesn't drop
its existing table.

### Headlamp's Prometheus plugin: confirmed viable, not yet switched over

FreeLens is out — Jake is standardizing on Headlamp. Headlamp's *core*
resource-usage display depends on `metrics-server`, not Prometheus at all
(unaffected either way). Separately, Headlamp ships a built-in, manually
enabled Prometheus plugin (Settings → Plugins → Prometheus, auto-detect
off, custom service address) that can point at any Prometheus-API-shaped
endpoint.

**Confirmed live:** SigNoz genuinely exposes a real Prometheus-HTTP-API-
compatible endpoint (`/api/v1/query`, `/api/v1/query_range`) — not just a
custom schema. `curl`'d it directly (via a browser-session JWT for the
test) and got back correctly-shaped Prometheus vector results, including
the federated `up` series. It requires `Authorization: Bearer <token>` —
SigNoz's Settings → API Keys is the durable way to mint one (the JWT used
for this test is a short-lived login-session token, not meant for this).
**Not yet wired into Headlamp** — that's Jake's hands, pointing Headlamp's
plugin at `https://signoz.jakerobb.org` (once exposure is live) with a
real API key, and reporting back whether the plugin's UI actually
round-trips correctly end-to-end. Only remove `kube-prometheus-stack` if
that's a clean yes.

## signoz-alert-relay (SigNoz alerts into Alertmanager)

ntfy reports *changes*; it can't show what's firing right now. Prometheus's
alerts already live in Alertmanager, which can (its UI, and the Glance Alerts
widget that reads its API), but SigNoz's alerts went straight from SigNoz's
webhook channel to `ntfy-alertmanager` and never touched it. The rules stay in
SigNoz (that's the direction of travel; Prometheus is for what can't move);
only their *delivery* is routed through Alertmanager so it holds every active
alert.

[`signoz-alert-relay`](apps/signoz-alert-relay/application.yaml) is a ~100-line
stdlib Python script
([`manifests/signoz-alert-relay/relay.py`](../manifests/signoz-alert-relay/relay.py))
run from a ConfigMap on a stock `python` image (kustomize's `configMapGenerator`
rolls the pod when the script changes). SigNoz's webhook sends Alertmanager's
*notification* schema; Alertmanager's intake (`POST /api/v2/alerts`) takes a
bare list of nearly the same shape, so the relay unwraps `alerts[]`, adds a
`source=signoz` label, and settles `endsAt`: **firing** gets now + 6h
(`FIRING_TTL_SECONDS`), **resolved** keeps SigNoz's resolve time, which
Alertmanager treats as resolved at once. It keeps no state, so a restart loses
nothing.

- **Delivery changes for SigNoz alerts.** They now take the Prometheus route:
  grouped by `alertname`/`namespace`, 30s `group_wait` before the first
  message, 4h `repeat_interval` reminders, silenceable in Alertmanager, then
  `ntfy-alertmanager` → ntfy. Before, each webhook went to ntfy immediately
  with no reminders.
- **The TTL is a backstop, not the mechanism.** It matters only if a
  "resolved" notification is lost; the alert then expires after 6h rather than
  staying active forever. It must exceed SigNoz's re-notify interval, or a
  still-firing alert would drop out of Alertmanager in between. Every rule in
  `terraform/signoz` sets `renotify` explicitly (firing, 4h); SigNoz has no
  TTL of its own. That the 4h re-send really happens is unobserved, so the relay
  logs each webhook body (`LOG_PAYLOADS=1`) to measure it on a real
  long-running alert; turn the logging off after.
- **Cutover is Terraform-side.** `signoz_notification_channel.ntfy` in
  [`terraform/signoz/alert-packet-loss.tf`](../terraform/signoz/alert-packet-loss.tf)
  points at the relay's Service. Merge first (so the relay exists and the
  `signoz` CiliumNetworkPolicy allows SigNoz → relay), then `terraform apply`;
  revert that URL to go back to the old direct path. Tested 2026-10-30
  end to end with a synthetic alert (relay → Alertmanager → ntfy, firing and
  resolved); the SigNoz → relay hop itself is only exercised after the apply.
- **Network:** SigNoz → relay is the one new rule (in `signoz.yaml`); the relay
  → Alertmanager hop is inside `monitoring`, already allowed.

## Glance (deployed 2026-09-23; the homelab dashboard since 2026-10-10)

The dashboard, [Glance](https://github.com/glanceapp/glance). It started as a
trial alongside Homepage; Homarr was ruled out because its config lives in a
database rather than files. After more than a week of exclusive use Homepage
was retired (its Application, manifests, widget-credential ExternalSecrets
and Authelia/ReferenceGrant entries removed, along with the
`gethomepage.dev/*` annotations on other apps' routes) and Glance moved from
`glance.jakerobb.org` to `home.jakerobb.org`; the old hostname is gone.
Deployed as [`apps/glance/`](apps/glance/application.yaml) →
[`manifests/glance/`](../manifests/glance/).

- **Kustomize, not a plain manifest directory** (the first app here to use
  it) — solely for `configMapGenerator`. Glance's file-watch auto-reload
  doesn't survive a ConfigMap volume update (the atomic symlink swap
  deletes the watched file, which Glance's docs say stops the watch for
  good), so without a hash-suffixed ConfigMap name, config edits would
  never reach a running pod. `glance.yml` and `custom.css` live as real
  files in that directory; any edit rolls the pod on sync. See the
  comment in [`kustomization.yaml`](../manifests/glance/kustomization.yaml).
- **Auth: Gateway forward-auth** (same `ExternalAuth` filter as
  searxng/signoz), Glance's own built-in login left off. Needed
  the `access_control` rule in [`apps/authelia/application.yaml`](apps/authelia/application.yaml)
  and a `glance` entry in [`apps/authelia/referencegrant.yaml`](apps/authelia/referencegrant.yaml).
- **Kubernetes widget via Prometheus, not the Kubernetes API.** Glance has
  no native Kubernetes widget; it's a `custom-api` widget querying
  kube-prometheus-stack's Prometheus in-cluster (node-exporter +
  kube-state-metrics). The Metrics API (the Kubernetes API's
  metrics endpoint) returns quantity strings (`123456789n`, `1234Ki`) that Glance's template
  language can't parse into numbers. Upshot: no ServiceAccount/RBAC for
  this pod at all.
- **Weather:** Glance's built-in `weather` widget (hourly bars) plus a
  `custom-api` widget over Open-Meteo's daily forecast for today's
  high/low and a 5-day view, which the built-in one lacks.
- **App links are a static `bookmarks` list.** Glance has no service
  discovery, so a new app needs a line in `glance.yml`.
- **Font:** Helvetica via `custom.css`, with `tabular-nums` so changing
  numbers don't shift width (the stock JetBrains Mono gets that for free).

## truenas-exporter (deployed 2026-09-24)

Pool capacity/health for Glance's Storage widget, via Prometheus. Our own
exporter, [`jakerobb/truenas-exporter`](https://github.com/jakerobb/truenas-exporter)
(Go, `FROM scratch`, published to Docker Hub by that repo's GHA workflow),
deployed as [`apps/truenas-exporter/`](apps/truenas-exporter/application.yaml) →
[`manifests/truenas-exporter/`](../manifests/truenas-exporter/).

- **Why not TrueNAS's built-in Graphite export + `graphite_exporter`:**
  TrueNAS 25.10's generated `netdata.conf` sets `diskspace = no`, so the
  export carries no pool-space metrics at all. Re-enabling it means
  hand-editing `/etc/netdata/netdata.conf` on the HexOS host and redoing
  that after every update — not declarative, and HexOS may not allow it.
- **Why not REST from Glance directly:** TrueNAS 25.x answers the API key
  with `403` on the (deprecated) REST API. It works only over the JSON-RPC
  websocket API, which Glance's `custom-api` widget can't speak.
- **Why our own exporter:** the existing community ones had 0–5 stars and a
  single maintainer each, which is a poor fit for a code path holding a
  TrueNAS API key. Ours is about 300 lines with one dependency.
- **TLS:** `wss://` only (TrueNAS 25.04+ revokes API keys used over plain
  `ws://`). TrueNAS still has its factory self-signed cert (CN=localhost),
  so the exporter pins its SHA-256 fingerprint (`TRUENAS_TLS_FINGERPRINT` in
  the Deployment) rather than skipping verification. If the cert is ever
  regenerated, `truenas_up` goes to 0 and the pod logs the new fingerprint.
- **Scraping:** a `ServiceMonitor` (first one in this repo outside
  kube-prometheus-stack's own bundle), 60s interval. Each scrape opens a
  fresh websocket session; there's no background polling.
- **Metrics:** `truenas_pool_used_bytes`/`truenas_pool_available_bytes`
  (usable space from the pool's root dataset, matching the TrueNAS UI) and
  `truenas_pool_raw_*_bytes` (vdev capacity including parity), plus
  `truenas_pool_healthy`, `truenas_pool_status`, `truenas_up`. See the
  exporter's README for the full list.
- **Alerts** (added 2026-12-10,
  [`prometheusrule.yaml`](../manifests/truenas-exporter/prometheusrule.yaml)):
  `NASPoolUnhealthy` (critical), `NASPoolFilling` (warning over 80% used,
  critical over 90%) and `NASExporterCantReachTrueNAS` (warning). The pool
  series disappear while TrueNAS can't be queried, so the last one is what
  keeps the first two from going quietly blind.
- **Secret:** a dedicated API key (its own, not shared with any dashboard): the `truenas-exporter-api-key` item in the
  `homelab-k8s` 1Password vault, synced by External Secrets Operator.

## unpoller (migrated from Docker Compose, 2026-09-28)

UniFi controller metrics (devices, clients, DPI, sites), polled from the
Cloud Gateway Fiber by [unpoller](https://github.com/unpoller/unpoller).
The first service moved under the "Compose workload migration" plan in
[Compose workload migration](../docs/todo/done/compose-workload-migration.md) (ntfy went earlier, on its own). Deployed as
[`apps/unpoller/`](apps/unpoller/application.yaml) →
[`manifests/unpoller/`](../manifests/unpoller/).

- **InfluxDB → Prometheus.** On Compose it wrote to InfluxDB's `unifi`
  bucket. Here it serves `/metrics` (unpoller's native Prometheus output),
  scraped by a `ServiceMonitor` every 30s, the same as truenas-exporter. The
  UniFi controller only updates traffic stats about every 30s, so
  `UP_PROMETHEUS_INTERVAL` (unpoller's cache refresh) matches that.
- **Long-term history lives in SigNoz.** Prometheus keeps only 10 days, so
  `{job="unpoller"}` was added to SigNoz's `/federate` selectors
  ([`apps/signoz/application.yaml`](apps/signoz/application.yaml)). Measured
  before enabling it: about 4.6k series and 1.1MB per scrape with DPI on
  (49 clients, 10 devices), roughly a tenth of the rest of the federated set.
  The InfluxDB `unifi` history was not migrated; unpoller's Influx and
  Prometheus schemas differ enough that it's not worth converting.
- **No PVC, no UI, no Authelia.** Unpoller is stateless and only exposes
  `/metrics` inside the cluster (no `HTTPRoute`), so there's nothing to put
  behind forward-auth.
- **Credentials:** the same read-only local UniFi account Compose used,
  from the `unpoller-unifi-credentials` item (`username`, `password`) in the
  `homelab-k8s` 1Password vault, synced by External Secrets Operator
  ([`../manifests/external-secrets-config/unpoller.yaml`](../manifests/external-secrets-config/unpoller.yaml)).
  Kept over a UniFi API key because those carry the creating admin's full
  permissions. The password is read with unpoller's `file://` prefix from
  the mounted Secret, so it doesn't show in `kubectl describe pod`.
- **Controller URL** is `https://gateway.lan`,
  not the `47Net.lan` name Compose used, which also resolves to three IPv6
  addresses.
- **Hardened pod.** The image is `distroless/static`, which defaults to
  root; the pod runs as 65532 with a read-only root filesystem and all
  capabilities dropped.
- **Dashboards** are in SigNoz, managed by Terraform
  ([`../terraform/signoz/unifi-dashboards.tf`](../terraform/signoz/unifi-dashboards.tf)):
  ports of unpoller's six stock Grafana dashboards, plus a UniFi Power
  dashboard for PoE, the PDU and the UPS Tower. They replace the InfluxDB
  versions in the Compose Grafana, which stopped getting data with this
  migration. They're PromQL, because federation delivers every series as an
  untyped gauge and SigNoz's query builder only offers `rate` on counters.
- **Alert on stale data.** When a poll fails, unpoller keeps serving its last
  good snapshot, so `up` and `absent()` on a device metric don't notice.
  `UnpollerDataStale`
  ([`prometheusrule.yaml`](../manifests/unpoller/prometheusrule.yaml)) watches
  the snapshot's age instead.

## nut-exporter (replaced Compose's NUT relay and web UI, 2026-09-29)

UPS metrics for both UPSes, the rack CyberPower CP1500PFCRM2U and the
office UniFi UPS Tower, from
[nut-relay](https://github.com/jakerobb/nut-relay).
Deployed as [`apps/nut-exporter/`](apps/nut-exporter/application.yaml) →
[`manifests/nut-exporter/`](../manifests/nut-exporter/). It replaced two
Compose services rather than moving them: `nut-influx-relay` (which wrote to
InfluxDB) and `nut-webui` (webnut).

- **Our own exporter.** nut-relay *is* nut-influx-relay, renamed and
  reworked the same day to add a Prometheus output alongside the InfluxDB
  one (one per process, picked by `output:` in its config; the InfluxDB
  mode is unchanged). In Prometheus mode it exports every numeric NUT variable as
  `nut_<variable>` with a `ups` label, `ups.status` as one 0/1 series per
  flag, and `nut_up` per UPS. Values from a failed poll are dropped after
  three missed polls rather than repeated. Details are in its README.
- **Why not DRuggeri/nut_exporter,** the usual choice (tried first): its
  NUT client library (`go.nut`, unchanged since 2024) sends `LIST CLIENT`
  and `GET NUMLOGINS` before reading anything. The Tower's NUT server
  answers both with `ERR INVALID-ARGUMENT`, and `go.nut` then waits for an
  end-of-list line that never comes. Our exporter only sends `LIST VAR`.
- **nut-upsd stays on rpi5-1.** The rack UPS is plugged into it over USB,
  and rpi5-1's own `nut-monitor` shuts it down on low battery. The exporter
  reads upsd over the LAN (`192.168.102.2:3493`) and the Tower directly
  (`192.168.0.9:3493`). Neither needs a login to read variables, so there's
  no credential.
- **Plain NUT to the Tower.** It also offers STARTTLS (which the old relay
  used), but plain reads work from every worker, and with a self-signed
  certificate TLS wouldn't be verified anyway.
- **Config** is `config.yaml`, turned into a ConfigMap by kustomize's
  `configMapGenerator` (same as Glance), so an edit rolls the pod.
- **Long-term history in SigNoz.** `{job="nut-exporter"}` was added to
  SigNoz's `/federate` selectors, about 100 series. The InfluxDB `upsd`
  history was not migrated.
- **Dashboard:** a section per UPS on SigNoz's Power dashboard (formerly
  "UniFi: Power",
  [`../terraform/signoz/dashboard-unifi-power.tf`](../terraform/signoz/dashboard-unifi-power.tf)).
  The Tower's section replaced the one built on unpoller's metrics, so both
  UPSes show the same panels.
- **Alerts** (new; nothing alerted on the UPSes before), per UPS:
  `UPSOnBattery` (1m), `UPSBatteryLow` (critical), `UPSOverloaded` (over
  80% of rated real power for 15m) and `UPSNotReporting` (`nut_up` 0 for
  5m), in
  [`../manifests/nut-exporter/prometheusrule.yaml`](../manifests/nut-exporter/prometheusrule.yaml).
- **Removed:** `nut.jakerobb.org` (its LAN route and Authelia rule), the
  Glance tile, and the relay's InfluxDB token from
  `docker-compose/.env.sops.env`.

## Karma (the active-alerts dashboard)

ntfy says when an alert *changes*; [Karma](https://github.com/prymitive/karma)
at `karma.jakerobb.org` shows what's firing right now, grouped and filterable
(by `source`, `severity`, namespace, ...), with silencing. The Glance Alerts
widget is the at-a-glance summary; Karma is the click-through. Deployed as
[`apps/karma/`](apps/karma/application.yaml) → [`manifests/karma/`](../manifests/karma/),
bare manifests (no official chart) in the existing `monitoring` namespace, since it only exists to
show that stack's Alertmanager.

- **One upstream: Alertmanager.** SigNoz's alerts are in it too, via
  [`signoz-alert-relay`](apps/signoz-alert-relay/application.yaml), tagged
  `source=signoz` (Prometheus's own carry no `source` label), so Karma needs no
  SigNoz integration. Until that relay is live Karma shows only Prometheus's
  alerts.
- **In-cluster upstream, public links.** Karma reads the Alertmanager Service
  directly; `external_uri` makes its links point at `alertmanager.jakerobb.org`.
  `proxy: true` sends silences from the Karma pod to Alertmanager, so the
  browser never calls Alertmanager cross-origin.
- **Default view hides `Watchdog`** (always firing by design) and shows only
  active alerts; both are `filters.default` in
  [`karma.yaml`](../manifests/karma/karma.yaml). The history view is off: it
  queries Prometheus through each alert's `generatorURL`, which is behind
  Authelia and unreachable from the pod, and SigNoz alerts have no Prometheus
  behind them.
- **Auth:** Authelia forward-auth with `two_factor`, same as Alertmanager's own
  UI, since Karma can create and expire silences. It has no login of its own.
- **Probes** use `/health` (answers "Pong" without calling Alertmanager), so an
  Alertmanager outage shows in Karma's UI instead of restarting it.
- **Verified 2026-10-30** on the jump box's Docker (UID 65534, read-only root,
  no capabilities, the shipped `karma.yaml`): it parsed the config, collected
  Alertmanager's alerts and served `/health`. The Gateway route and the
  Authelia rule are only exercised after merge.

## restock-radar (new, deployed 2026-10-05)

Stock and price alerts for UniFi store products, from
[restock-radar](https://github.com/jakerobb/restock-radar). Deployed as
[`apps/restock-radar/`](apps/restock-radar/application.yaml) →
[`manifests/restock-radar/`](../manifests/restock-radar/). It replaces
ChangeDetection's and Browserless's store watches (ChangeDetection itself moved to the cluster the same day, see
[change-detection](#change-detection-migrated-from-docker-compose-2026-10-05)).

- **No browser.** It reads the JSON the store's Next.js frontend serves at
  `/_next/data/{buildId}/us/en/products/{slug}.json` (status, price and
  restock ETA per variant), one request per product category (a page lists every product in its family) every 5 minutes
  with jitter. It backs off if the store returns 403/429/503. See the app's
  DESIGN.md.
- **Watch list** is `config.yaml`, seeded from the 26 store products in
  ChangeDetection (the three non-store watches were dropped). Every variant of
  a product is watched. Add a product by adding its slug and merging.
- **Alerts** go to the `restock-radar` topic on the in-cluster ntfy, which has
  no auth, so there's no token. The first poll of a variant is a silent
  baseline; after that, each stock status change and each price change
  notifies. An item that fails three checks in a row raises one alert, and
  one more when it recovers.
- **State** is a SQLite file on a 1Gi `hexos-iscsi` PVC. One replica with
  `Recreate`. After a HexOS outage iSCSI volumes can go silently read-only;
  delete the pod to recover. Losing the volume only costs history: the next
  start re-baselines silently.
- **Web UI** at `https://restock-radar.jakerobb.org`: every product with its
  variants, status and price, the time of the last sync, and a form to add a
  product by slug or store URL. The app has no login, so the route is gated by
  Authelia (`two_factor`) like Glance and SearXNG: an HTTPRoute with the
  `ExternalAuth` filter, a rule in Authelia's `access_control`, and this
  namespace in the `authelia` ReferenceGrant. Products added in the UI live in
  the database next to the ones from `config.yaml`; config entries are
  authoritative for themselves (removing one unwatches it), UI additions
  persist. The JSON API (`/v1/products`, `/v1/events`, `/health`) is served on
  the same host.
- **Metrics and alerts.** `/metrics` is scraped by a ServiceMonitor, federated
  into SigNoz (`{job="restock-radar"}` in `apps/signoz/application.yaml`), and
  [`../terraform/signoz/alert-restock-radar.tf`](../terraform/signoz/alert-restock-radar.tf)
  raises five alerts through the ntfy-alertmanager channel:
  "Restock Radar stalled" (no fetch has succeeded for an hour, or the metric
  has been missing for 30 minutes), "notifications stuck" (detected changes
  undelivered for 30 minutes), "notification rejected" (ntfy refused one for
  good, so it was dropped), "backup stale" (no backup in 36 hours) and
  "publish stale" (no publish of the public site in an hour, once publishing
  is on).
  `restock_radar_fetches_total{result}` says whether a stall was the store
  blocking us (`blocked`), its JSON changing (`schema`), or something else.
- **Backups.** Products added in the UI exist only in the database, so the app
  copies it (SQLite `VACUUM INTO`, safe while running) to the
  `restock-radar-backups` volume every 24 hours and keeps the newest 14
  (`backup_dir` in `config.yaml`). That volume is `hexos-nfs`, a different
  dataset on the NAS from the iSCSI data volume, the same split
  `homeassistant-backups` and `scrypted-backups` use. **VolumeSnapshots were
  considered and not used:** none of it exists here (no snapshot controller, no
  `VolumeSnapshotClass`, snapshots off in democratic-csi's values), and turning
  it on changes the storage path every PVC shares ([VolumeSnapshots for the iSCSI volumes](../docs/todo/ready/volumesnapshots-for-the-iscsi-volumes.md) has the details).
- **Restoring a backup.** Scale the app down, copy a backup over the live
  database from a throwaway pod that mounts both volumes, and scale it back up:

```bash
kubectl -n restock-radar scale deploy/restock-radar --replicas=0
kubectl -n restock-radar apply -f - <<'EOF'
apiVersion: v1
kind: Pod
metadata:
  name: restore
  namespace: restock-radar
spec:
  restartPolicy: Never
  securityContext:
    runAsNonRoot: true
    runAsUser: 65532
    runAsGroup: 65532
    fsGroup: 65532
    seccompProfile:
      type: RuntimeDefault
  containers:
    - name: restore
      image: busybox:1.38.0
      command: ["sleep", "3600"]
      securityContext:
        allowPrivilegeEscalation: false
        capabilities:
          drop: [ALL]
      volumeMounts:
        - {name: data, mountPath: /data}
        - {name: backups, mountPath: /backups, readOnly: true}
  volumes:
    - name: data
      persistentVolumeClaim: {claimName: restock-radar-data}
    - name: backups
      persistentVolumeClaim: {claimName: restock-radar-backups}
EOF
kubectl -n restock-radar exec restore -- ls -l /backups
kubectl -n restock-radar exec restore -- sh -c 'rm -f /data/restock-radar.db* && cp /backups/restock-radar-YYYYMMDD-HHMMSS.db /data/restock-radar.db'
kubectl -n restock-radar delete pod restore
kubectl -n restock-radar scale deploy/restock-radar --replicas=1
```

  (Pick the file from the `ls`, and run the `kubectl` lines on rpi5-1.) The
  copy is a normal database file; the app migrates it forward if it's from an
  older version.
- **Hardening.** The namespace enforces the `restricted` Pod Security Standard,
  and the pod has a readiness probe. The app rate limits adding products,
  caps the watch list, sets a strict Content-Security-Policy, and stops
  retrying a notification ntfy permanently rejects instead of letting it block
  the queue (see the app's DESIGN.md). Renovate also covers the
  `jakerobb/restock-radar` repo now (its token needs access to it), along with
  the other three Go apps.
- **Image** is `docker.io/jakerobb/restock-radar:<timestamp>@sha256:<digest>`
  (`YYYYMMDDHHMMSS`, so every publish gets a new tag), and Renovate bumps both
  the tag and the digest. It needs `maxMajorIncrement: 0` for `jakerobb/*`
  images in `renovate.json`, or it skips the timestamp tags as implausibly large
  version jumps.
- **Public site.** The app publishes a static snapshot of its read API, and
  its public UI, to Cloudflare R2 after every poll and edit, and Cloudflare
  serves it at [`restock-radar.dev`](https://restock-radar.dev), so the public
  never reaches the LAN (the app's `docs/static-publish-plan.md`). The bucket,
  hostname, Cache Rule, page rewrite, headers and CORS are
  [`../terraform/cloudflare/restock-radar-dev.tf`](../terraform/cloudflare/restock-radar-dev.tf).
  The app's side is the `publish:` block in `config.yaml`, with its keys from
  the `restock-radar-r2` Secret
  ([`../manifests/external-secrets-config/restock-radar.yaml`](../manifests/external-secrets-config/restock-radar.yaml)).
  If publishing stops, the site keeps serving the last snapshot, and SigNoz
  alerts after an hour without a publish.
  - **Keys.** In the Cloudflare dashboard, R2 → Manage API tokens → Create
    Account API token: Object Read & Write, applied to the `restock-radar` and
    `restock-radar-preview` buckets only, limited to the home IP, no expiry.
    Put its Access Key ID and Secret Access Key in a 1Password item
    `restock-radar-r2`, fields `access-key-id` and `secret-access-key`, then
    restart the pod so it reads them
    (`kubectl -n restock-radar rollout restart deploy/restock-radar`).
  - **Checking it.** Open the site and a product page by its own link, which
    the page rewrite answers with `index.html`. From rpi5-1:

```bash
curl -sI https://restock-radar.dev/p/us/u7-iw   # 200, text/html, Cache-Control: no-cache
curl -s https://restock-radar.dev/latest.json    # a snapshot from the last few minutes
kubectl -n restock-radar logs deploy/restock-radar --since=15m | grep -E 'published snapshot|publish failed'
```

  - **The preview bucket.** The site was checked end to end on
    `restock-radar-preview` at `preview.restock-radar.dev` before going live
    (December 2026; the app's plan records what the check found). The bucket
    is kept, detached, for trying a risky change the same way: set its
    `attach` in the Terraform to true and point `config.yaml` at it, then back.
    Cloudflare caches a 404 for a few minutes, and every page shares
    `index.html`'s one cache entry, so a page opened before the first publish
    to a bucket shows "Not Found" until that expires.
  - **Taking it down.** `restock_radar_live = false` in the Terraform detaches
    the domain; `enabled: false` in `config.yaml` stops publishing. Either
    leaves the bucket as it is.
- **Push alerts.** Visitors to the public site can subscribe to products, and
  the app sends their alerts as web push (its DESIGN.md, Push alerts). The
  subscriber service that keeps their devices and subscriptions is a
  Cloudflare Worker on `restock-radar.dev/api/*`, deployed from the app's
  repo, with its D1 database, Turnstile widget and route in
  [`../terraform/cloudflare/restock-radar-dev.tf`](../terraform/cloudflare/restock-radar-dev.tf).
  The app pulls from it every 15 seconds and POSTs to the browsers' push
  services, both over the HTTPS egress the NetworkPolicy already allows. The
  app's side is the `push:` block in `config.yaml`, with its keys from the
  `restock-radar-push` Secret
  ([`../manifests/external-secrets-config/restock-radar.yaml`](../manifests/external-secrets-config/restock-radar.yaml)).
  SigNoz alerts when it hasn't synced for 15 minutes.
  - **Keys.** Two 1Password items in `homelab-k8s`: `restock-radar-sync`,
    field `home-token`, the same value as the Worker's `HOME_TOKEN`; and
    `restock-radar-vapid`, field `private-key`, from
    `restock-radar vapid-keys` (from the app's `src/`:
    `go run ./cmd vapid-keys`), with its public key kept beside it in a field
    `public-key` for the web app. Restart the pod after changing either.
    Never replace the VAPID key casually: devices subscribed with the old
    public key stop getting alerts.
  - **Your own alerts.** A third item, `restock-radar-owner`, field
    `subscriber-id`, holds your own subscriber ID (its own
    `restock-radar-owner` Secret). With it, the app keeps every product on the
    watch list subscribed under that ID, so your alerts come as web push too,
    alongside ntfy. To set it up: on your phone, add restock-radar.dev to the
    home screen, open it from there, turn on alerts for any product, then on
    the Alerts page show the recovery link and copy the part after `#id=`.
    Save it in the item and restart the pod. Making a new recovery link in
    the app replaces the ID, so update the item (and restart) after doing
    that. Change which events you get, or remove a product, in the web app:
    the app leaves your changes alone.
  - **Checking it.** From rpi5-1, with a port-forward to the pod (the app's
    debug skill):

```bash
kubectl -n restock-radar logs deploy/restock-radar --since=15m | grep -E '"push'
curl -s localhost:8080/metrics | grep -E 'push_(syncs|deliveries)_total|last_push_sync|push_(targets|subscriptions|outbox)'
```

  - **Turning it off.** `enabled: false` under `push:` in `config.yaml`. The
    copy and the outbox stay in the database; turning it on again carries on
    from the events after the last one it matched, sending only those still
    fresh (a restock within 5 minutes, anything else within an hour).
- **PR previews.** Each open restock-radar PR labelled `preview` runs as an
  offline copy on the last nightly backup, at `pr<N>-restock-radar.jakerobb.org`
  and `pr<N>-restock-radar-dev.jakerobb.org`, from the
  [`restock-radar-preview`](apps/restock-radar-preview/applicationset.yaml)
  ApplicationSet. See [Restock Radar PR previews](../docs/restock-radar-previews.md).
- **Test fixture refresh (added 2026-12-18).** Weekly, the
  [`restock-radar-fixture`](apps/restock-radar-fixture/application.yaml)
  CronJob makes restock-radar's end-to-end test fixture from the newest backup
  and opens a pull request with it. It runs here, not as a scheduled workflow,
  because the scrubbing reads the unscrubbed backup (the subscribers' push
  keys), which nothing a public repo's pull request can steer may touch; the
  ARC runners can be. See
  [Restock Radar test fixture refresh](../docs/restock-radar-fixture.md).

## NetworkOptimizer (migrated from Docker Compose, 2026-09-28)

[NetworkOptimizer](https://github.com/Ozark-Connect/NetworkOptimizer) (UniFi
config auditing, LAN/WAN speed tests, path analysis). It replaces the
Compose `optimizer` and `network-optimizer-speedtest` services. Deployed as
[`apps/network-optimizer/`](apps/network-optimizer/application.yaml) →
[`manifests/network-optimizer/`](../manifests/network-optimizer/).

- **One pod, two containers.** The .NET app (`:8042` UI/API, `:5201` iperf3
  server) and the OpenSpeedTest nginx (`:3000`) share a pod so they always
  sit behind the same LoadBalancer IP on the same node.
- **Two ways in.**
  - `https://optimizer.jakerobb.org`: UI and API through the Gateway.
    `TRUSTED_PROXIES=10.244.0.0/16` (the pod CIDR Envoy connects from) makes
    the app honor `X-Forwarded-For`.
  - `http://speedtest.jakerobb.org:3005` and iperf3 on `:5201`: a dedicated
    L2 LoadBalancer IP, `192.168.102.129`. It's pinned so the address
    stays stable, and its DNS record comes from external-dns's new
    `service` source. The Gateway is skipped on purpose: upstream warns that
    proxies, and HTTP/2 multiplexing in particular, distort speed test
    results, and iperf3 isn't HTTP anyway. Plain HTTP on :3005 is how it
    worked on Compose too.
- **Networking trade-off (evaluated and kept, 2026-09-28).** Compose used
  `network_mode: host` on rpi5-1. Jake chose a LoadBalancer IP over
  `hostNetwork` pinned to one node, and after testing (see "Measured
  throughput" below) it stays:
  - The pod *prefers* nodes with `homelab.jakerobb.org/nic-speed-mbps` above
    9999 (the MS-A2 workers; see
    [`../talos/README.md`](../talos/README.md#node-nic-speed-labels-added-2026-09-28)),
    then above 1999. It can still fall back to any worker.
  - Only 10GbE workers may announce the IP
    ([`../talos/cilium/l2-announcement-policy-10g.yaml`](../talos/cilium/l2-announcement-policy-10g.yaml)),
    so the MBP's 2.5GbE link never carries test traffic even when it isn't
    running the pod.
  - Cilium's L2 announcements don't support `externalTrafficPolicy: Local`,
    so the lease holder may be the *other* MS-A2 worker. Traffic then takes
    an extra hop and is SNATed, and the app sees that node's IP instead of
    the client's. Browser speed test results aren't affected, since they're
    POSTed through the Gateway with `X-Forwarded-For`. iperf3 client
    attribution and path analysis may be. Check which node holds the lease
    with `kubectl -n kube-system get lease cilium-l2announce-network-optimizer-network-optimizer-lb`.
  - If this proves too lossy, the fallback is `hostNetwork` on one node,
    which needs a `privileged` PodSecurity label on the namespace.
  - **Path analysis uses the node's IP (changed 2026-09-28).** The app
    container's `HOST_IP` was `.129` at first, and every result failed with
    "Could not determine server position in network". The app looks
    `HOST_IP` up in UniFi's client list, and UniFi never sees a
    LoadBalancer IP as a client. It now comes from the downward API
    (`status.hostIP`), so it follows the pod to whichever worker it runs on,
    with no pinning. UniFi knows each worker's IP (the VM's own network
    adapter, on the MS-A2's switch port). Tests the app starts itself leave
    from that IP anyway, because pod egress is masqueraded to the node.
  - **Known upstream bug: VMs behind a hypervisor.** UniFi reports the
    MS-A2 VMs' uplink as the `proxmox` client (`192.168.102.21`) on port 25,
    not as the USW Pro HD 24. The app logs `Server position: ... on unknown
    port 25` and, for gateway tests, drops the switch hop and assumes 1 Gbps.
    That makes the "max" and efficiency grades wrong (e.g. 453%). Browser
    test paths from clients come out right (10 Gbps). Host networking
    wouldn't change this, since UniFi would still see the VM behind the
    Proxmox host. To be reported upstream (drafted 2026-09-28).
- **Measured throughput (2026-09-28)**, iperf3 with 6 streams from a 10GbE
  Mac on another VLAN, so routed by the gateway:
  - to the pod via `.129`: about 9.0 Gbps up and 9.3 Gbps down, which is
    line rate
  - worker-to-worker, pod networking vs host networking: the same within
    noise (about 63–68 Gbps)

  Tests that terminate *on* the gateway top out around 4.4 / 2.5 Gbps from
  the Mac directly, too: that's the gateway's CPU, not the cluster. The
  browser speed test's upload half (about 5.7 Gbps) is the browser's limit,
  since iperf3 moves 9 Gbps the same way.
- **Storage:** a 5Gi `hexos-iscsi` PVC at `/app/data` (SQLite + WAL,
  `.credential_key`, license, reports), seeded from rpi5-1's `~/docker/data`
  before the first sync. It's block storage because upstream documents SQLite
  WAL problems on NFS. `/app/logs` is an `emptyDir`, since it only mirrors
  stdout.
- **Auth: in-app OIDC against Authelia**, not the `ExternalAuth` filter.
  Forward-auth would block the speed test page's unauthenticated POST to
  `/api/public/speedtest/results` from arbitrary LAN devices, and the app
  has its own federated login anyway. The Authelia client is
  `network-optimizer` in [`apps/authelia/application.yaml`](apps/authelia/application.yaml)
  (`two_factor`, `client_secret_post`, PKCE S256). The provider itself is
  configured in the app and stored in its db, so it's a one-time GUI step:
  **Settings > Identity**, add an OIDC provider with
  - the generic OIDC preset, whose fixed scheme `oidc` gives the redirect
    URI `https://optimizer.jakerobb.org/signin-oidc/oidc`
  - issuer/authority `https://auth.jakerobb.org`
  - client ID `network-optimizer`
  - client secret from the 1Password item `network-optimizer-oidc-client-secret`
  - PKCE on
  - scopes `openid profile email`

  SSO is linked to Jake's account via Authelia's `sub` for user `jake`
  (`authelia storage user identifiers export` in the Authelia pod shows it).
  The built-in `admin` account stays enabled on purpose as an emergency
  fallback. If SSO ever locks you out anyway, set `NETOPT_RECOVERY=1` on the
  container for one boot (see upstream's `docker/DEPLOYMENT.md`).
- **In-app InfluxDB target (gotcha found at cutover).** The app's
  monitoring feature was configured in its own UI (stored in the db, not in
  any env var) to write to InfluxDB at `http://localhost:8086`. That worked
  under host networking on rpi5-1 and fails from the pod with `Connection
  refused`. Fixed in the UI (Settings, InfluxDB URL) by pointing it at
  `http://rpi5-1.lan:8086`, the Compose InfluxDB, which is published on the
  host. Superseded on 2026-09-29 by the app's own InfluxDB; see below.
- **Version:** stable `2.9.0` for both containers (on `2.9.0-preview2` to
  `-preview7` from 2026-09-24 to 2026-10-01, to test a feature the developer
  asked for). The migrated db was last opened with 2.9.0, so don't drop back to
  2.8.x. Renovate tracks the tags from here.
- **Pod security:** `baseline`, not hardened like unpoller/ntfy. The image's
  entrypoint starts as root to set the timezone and chown the data dir, then
  drops to UID 1654 with `gosu`, and traceroute/ping rely on `NET_RAW`. The
  two TCP buffer sysctls from upstream's compose file are on Kubernetes'
  safe list; `tcp_mtu_probing` isn't, so it's omitted.
- **Dashboard:** linked from Glance's `bookmarks`. No Cloudflare DNS
  cleanup is needed: `optimizer.jakerobb.org` only ever matched the
  `*.jakerobb.org → caddy.lan` wildcard CNAME, which the external-dns record
  overrides. The `optimizer.lan` UniFi DNS entry has been deleted, and so has
  the old Compose data on rpi5-1.

### Its own InfluxDB (added 2026-09-29)

The app's time-series monitoring used the shared Compose InfluxDB on rpi5-1
until 2026-09-29, when a burst of its Flux queries grew `influxd` to 12.9G
RSS, exhausted the Pi's RAM and swap, and took LAN DNS down with it.
NetworkOptimizer is also the only InfluxDB user left once the Compose
observability stack retires, so it now has its own:
`influxdb-{deployment,pvc,service,httproute}.yaml` in
[`../manifests/network-optimizer/`](../manifests/network-optimizer/).

- **Why InfluxDB at all.** The app doesn't just write: every chart, Live
  View playback, ISP Health scoring and its hourly/daily rollups run Flux
  queries (76 of them, all in upstream's `MonitoringInfluxClient.cs`).
  Swapping in Prometheus would be a multi-week upstream rewrite, so it
  wasn't pursued.
- **Pinned to 2.x.** InfluxDB 3 has no Flux, so `renovate.json` holds the
  image below 3.0. See [InfluxDB 2.x pin → 3.x](../docs/todo/future/influxdb-2-to-3.md).
- **Memory.** 4Gi limit. Flux queries are capped at 1GiB each and 2.5GiB
  in total, with up to 8 running at once and 100 queued, so a runaway query
  fails on its own instead of getting the pod OOM-killed. If charts start
  failing with memory-limit errors, raise those env vars and the limit
  together. It prefers the MS-A2 workers over the MBP.
- **Storage.** 30Gi `hexos-iscsi`. The primary bucket was 12GB at
  migration with 79 of its 90 retention days filled (~155MB/day). The
  long-term bucket (365 days) is tiny.
- **No secrets in the manifests.** The metadata (org `home`, the `admin`
  user and token, the app's bucket-scoped token, bucket IDs) came from a
  `--full` restore of the Compose instance's backup, so the `admin`
  password is still the old `INFLUXDB_ADMIN_PASSWORD` from
  `docker-compose/.env.sops.env` (deleted from that file on 2026-10-01; it's
  in git history), and the app's stored token kept working. On an empty PVC the pod starts
  un-onboarded. Onboard it with `influx setup`, then either restore a
  backup the same way or re-run the app's InfluxDB setup wizard.
- **UI.** `https://influxdb.jakerobb.org`, moved here from
  `manifests/lan-routes/` and still behind Authelia. The Compose InfluxDB
  was retired 2026-10-01; its data directory stays on rpi5-1 (see below).

**Migration (2026-09-29).**

1. Onboarded the new pod with a throwaway admin (`influx setup`), took a
   full `influx backup` of the Compose instance (T0 = 02:36 UTC, 11GB
   gzipped, 14 minutes on the Pi), and ran `influx restore --full` into the
   new pod through `kubectl port-forward` from rpi5-1.
   - **Gotcha:** the restore replaces the metadata first, which revokes the
     throwaway token, so its next step fails with `401 Unauthorized`.
     Re-running the same restore with the Compose `admin` token works,
     and took 2 minutes.
2. Checked record counts per measurement against Compose over the same
   window. They matched exactly, e.g. 1,945,060,043 `interface_counters`
   values.
3. Deleted the buckets and tokens that came along but belong to the
   Compose stack: the `telegraf` and `unifi` buckets, and the unpoller and
   nut-influx-relay tokens. That left 12GB.
4. Changed the app's InfluxDB URL (Settings) to `http://influxdb:8086`.
   It switched at 03:28 UTC, and Compose got nothing after that.
5. Copied the points the app wrote to Compose between T0 and the switch:
   `influxd inspect export-lp --start 02:30Z` in the Compose container for
   both buckets (about 1.2M lines), then `influx write` into the new
   instance. Rewriting a point with the same series and timestamp
   overwrites it, so the overlap is harmless. Counts for that window
   matched too.

The app's buckets stayed in the Compose InfluxDB, untouched, as a
fallback. That InfluxDB was retired 2026-10-01, but its data directory
(`~/docker/influxdb/` on rpi5-1, about 17GB) was left in place, so the
fallback still exists on disk; delete it when you're sure.

## modbus-controller (migrated from Docker Compose, 2026-09-30)

[jakerobb/modbus-eth-controller](https://github.com/jakerobb/modbus-eth-controller), the HTTP front end that runs relay
programs against the Waveshare board at `modbus.lan:4196`. Deployed as
[`apps/modbus-controller/`](apps/modbus-controller/application.yaml) →
[`manifests/modbus-controller/`](../manifests/modbus-controller/).

- **Stateless.** The program files (`manifests/modbus-controller/programs/*.json`) are loaded once at startup, so
  `kustomization.yaml` generates a hash-named ConfigMap from them and an edit rolls the pod. The `Recreate` strategy and
  single replica keep two pods from driving the board at once.
- **No host networking.** Compose used `network_mode: host` to dodge its DNS problem (fixed 2026-09-28). In the
  cluster the pod uses the pod network, and `modbus.lan` resolves through CoreDNS's forward to the node's resolver.
  Traffic to the IoT VLAN depends on the UniFi rule described under
  [LAN routes](#lan-routes-replacing-caddy-added-2026-09-29).
- **Auth.** Forward-auth through Authelia, like the other non-OIDC apps. The `modbus.jakerobb.org` access-control rule
  already existed for the `lan-routes` version; the `modbus-controller` namespace was added to the Authelia
  `ReferenceGrant`.
- **Doorbell webhook bypass (2026-10-01).** UniFi Protect rings the doorbell with
  `POST https://modbus.jakerobb.org/run?program=doorbell&ignoreBody=true` and can't log in, so Authelia has a
  `bypass` rule for `POST` (and `GET`, for browsers and curl) on exactly that path and query, above the host's
  `two_factor` rule. The first version allowed only `GET` and missed Protect's `POST` (2026-10-05). Anything else on the host,
  including a different program or an extra query parameter, still needs a login. Checked offline with
  `authelia access-control check-policy` against a patched copy of the live config. If Protect's URL changes, the rule's
  regex in `apps/authelia/application.yaml` has to change with it.
- **Cutover.** Merging replaces the `lan-routes` HTTPRoute for `modbus.jakerobb.org` with the new one. Afterward, stop
  the Compose container on rpi5-1 and delete the stale `~/docker/modbus-programs/` copy.

## zwave-js-ui (migrated from Docker Compose, 2026-10-01)

Z-Wave JS UI, the Z-Wave controller's web UI and the Z-Wave JS WebSocket server Home Assistant connects to. The
controller is a network radio at `tcp://192.168.102.20:6638`, so nothing is hardware-pinned. Deployed as
[`apps/zwave-js-ui/`](apps/zwave-js-ui/application.yaml) →
[`manifests/zwave-js-ui/`](../manifests/zwave-js-ui/).

- **State is a PVC (`hexos-iscsi`, 1Gi).** The "store" holds the driver's node cache (`<homeId>.jsonl`,
  `.metadata.jsonl`, `.values.jsonl`), `nodes.json` (node names and locations) and `settings.json`. Losing the cache
  doesn't lose the network (the controller keeps that), but every node gets re-interviewed and the names are gone.
- **Restore gate.** The `restore` init container waits for `/store/.restored` before the app starts, so a fresh PVC
  can't start against an empty cache and trigger a re-interview of every node. The cutover below fills it. For a
  brand-new install with no old store, `kubectl exec ... -c restore -- touch /store/.restored` skips the wait.
- **Config ownership: seeded once, then the app's.** `settings.json` is copied in from the `zwave-js-ui-seed`
  ConfigMap only if the store has none. After that, UI changes persist on the PVC and git is not authoritative. Editing
  the ConfigMap later does nothing to a seeded store. (The reasoning is in [Z-Wave JS UI](../docs/todo/done/z-wave-js-ui-compose-workload-migration.md).)
- **Security keys are env vars, not file contents.** The S0/S2 and Long Range keys come from the
  `zwave-js-ui-security-keys` ExternalSecret (1Password item of the same name in `homelab-k8s`) as `KEY_*` env vars. The
  seed's key objects are empty on purpose: the app crashes at startup (`parseSecurityKeys`, `Cannot set properties of
  undefined`) if `securityKeys`/`securityKeysLongRange` are missing entirely, even with the env vars set. Tested on
  rpi5-1 with a scratch store before writing the manifest. Whether the env keys are actually applied could only be
  confirmed against the real controller, which is the first thing the cutover checks.
- **Non-root.** Runs as uid 1000 with all capabilities dropped (the image defaults to root; tested working as 1000).
- **Two Services.** `zwave-js-ui` (8091) sits behind the Gateway. The WebSocket server on 3000 is raw TCP and gets its
  own Service (`zwave-js-ui-ws`). It was a LoadBalancer VIP, `192.168.102.132`, published as `zwave-ws.jakerobb.org`,
  until Home Assistant moved into the cluster; since 2026-10-10 it's a ClusterIP. It has no authentication.
- **Auth.** Forward-auth through Authelia. The `zwave.jakerobb.org` rule already existed for the `lan-routes` version;
  the `zwave-js-ui` namespace was added to the Authelia `ReferenceGrant`. The app's own login (`gateway.authEnabled`)
  was already off, so the old `users.json` isn't carried over.

### Cutover

Before merging:

1. Create the 1Password Secure Note `zwave-js-ui-security-keys` in the `homelab-k8s` vault with six concealed fields:
   `S0_Legacy`, `S2_Unauthenticated`, `S2_Authenticated`, `S2_AccessControl`, `LR_S2_Authenticated`,
   `LR_S2_AccessControl`. The values are in the old Compose settings (the SOPS file this PR deletes, still in git
   history). In your own terminal, so they never land in a chat or log:

   ```bash
   git show origin/main:docker-compose/zwave-js-ui/settings.sops.json | sops -d --input-type json --output-type json /dev/stdin | python3 -c 'import json,sys; z=json.load(sys.stdin)["zwave"]; [print(k, v) for k, v in {**z["securityKeys"], **{"LR_"+k: v for k, v in z["securityKeysLongRange"].items()}}.items()]'
   ```

After merging (ArgoCD syncs; the pod sits at `Init:0/1` waiting for the restore):

2. compose-deploy removes the Compose container within about 5 minutes (`--remove-orphans`). Home Assistant's Z-Wave
   devices are unavailable from then until step 5. Confirm it's gone before copying, since the old container keeps
   writing to the store until it stops:

   ```bash
   docker ps -a --format '{{.Names}}' | grep -c zwave-js-ui
   ```

3. Copy the store in, from rpi5-1. This leaves the old store untouched, and skips settings (seeded fresh), logs, the
   re-downloadable config DB and the stale `*.lock` directories:

   ```bash
   sudo tar -C ~/docker/zwave-js-ui --exclude=./settings.json --exclude=./users.json --exclude=./logs --exclude=./.config-db --exclude=./sessions --exclude=./.session-secret --exclude='*.lock' -cf - . | kubectl -n zwave-js-ui exec -i deploy/zwave-js-ui -c restore -- sh -c 'tar -C /store -xof - && touch /store/.restored'
   ```

4. The pod starts. Check the log for a clean connect to the controller, that the nodes show alive in
   `https://zwave.jakerobb.org`, and that a **secure** device (a lock, if there is one) still responds. That's the
   check that the env-var keys were applied. If secure nodes don't respond, compare the 1Password values with the old
   file. A wrong key doesn't harm the controller.
5. In Home Assistant, reconfigure the Z-Wave JS integration's server URL to `ws://zwave-ws.jakerobb.org:3000` (it was
   the Pi's `:3010`). Later changed to `ws://zwave-js-ui-ws.zwave-js-ui.svc.cluster.local:3000` when Home Assistant
   moved in-cluster and the VIP was dropped.
6. After a few days of everything behaving, delete `~/docker/zwave-js-ui/` on rpi5-1. It holds the old store and the
   keys in `settings.json`, and is root-owned (`sudo rm -rf`). Until then it's the rollback: revert the PR and restore
   the Compose service.

## zigbee2mqtt (migrated from Docker Compose, 2026-10-01)

Zigbee2MQTT, the Zigbee network's brain and web UI. The coordinator is a network radio at `tcp://192.168.102.4:6638`, so
nothing is hardware-pinned. Deployed as [`apps/zigbee2mqtt/`](apps/zigbee2mqtt/application.yaml) →
[`manifests/zigbee2mqtt/`](../manifests/zigbee2mqtt/). It talks to the in-cluster Mosquitto at
`mosquitto.mosquitto.svc.cluster.local:1883`. (Mosquitto's own LoadBalancer VIP, `192.168.102.131`, was dropped
2026-10-10; it's a ClusterIP now.)

- **State is a PVC (`hexos-iscsi`, 1Gi).** `database.db` (the paired devices) and `coordinator_backup.json` are the
  parts that matter: losing them means re-pairing every Zigbee device. `configuration.yaml` also lives only here now: it
  holds the device and group friendly names, which stayed out of this public repo, so there's no seed ConfigMap and
  changes made in the UI persist on the PVC. Git is not authoritative for it.
- **The restore gate is a safety interlock, not a convenience.** If Zigbee2MQTT starts without a config it writes a
  default one with `network_key: GENERATE`, which forms a new network on the coordinator and orphans every paired
  device. The `restore` init container holds the pod until `scripts/zigbee2mqtt-cutover/restore.sh` has copied the data
  in and verified the key.
- **Network key: `!secret`, not an env var.** The obvious `ZIGBEE2MQTT_CONFIG_ADVANCED_NETWORK_KEY` doesn't keep the key
  out of the PVC: Zigbee2MQTT's `write()` persists whatever env overrides are applied, so the first device rename would
  copy the key into `configuration.yaml`. A `!secret` reference does survive writes. `configuration.yaml` says
  `network_key: '!secret network_key'` and the key sits in `secret.yaml`, mounted read-only from the
  `zigbee2mqtt-network-key` ExternalSecret (1Password item of the same name in `homelab-k8s`, one `network_key` field
  holding a JSON array). Tested on rpi5-1 with dummy values: the reference resolves, a device or channel write leaves
  it intact, and a read-only `secret.yaml` is tolerated. The PAN ID and extended PAN ID stay in the PVC's
  `configuration.yaml`. They're broadcast over the air, so they aren't secret the way the key is.
- **Non-root.** Runs as uid 1000 with all capabilities dropped (the image defaults to root; tested working as 1000).
- **Auth.** Forward-auth through Authelia. The `zigbee.jakerobb.org` rule already existed for the `lan-routes` version;
  the `zigbee2mqtt` namespace was added to the Authelia `ReferenceGrant`.

### Cutover

Before merging:

1. Create the 1Password Secure Note `zigbee2mqtt-network-key` in the `homelab-k8s` vault with one concealed field,
   `network_key`, holding the key as a JSON array of 16 numbers. In your own terminal, so the value never lands in a
   chat or log:

   ```bash
   sops -d docker-compose/zigbee2mqtt/configuration.sops.yaml | python3 -c 'import sys, yaml, json; print(json.dumps(yaml.safe_load(sys.stdin)["advanced"]["network_key"], separators=(",", ":")))'
   ```

After merging (ArgoCD syncs; the pod sits at `Init:0/1` waiting for the restore):

2. compose-deploy removes the Compose container within about 5 minutes (`--remove-orphans`). Zigbee devices that depend
   on the coordinator are unavailable from then until step 3 finishes. Mains-powered routers keep routing meanwhile.
3. On rpi5-1, dry-run the safety checks, then run it for real. The checks refuse to continue if the old container is
   still up, the pod isn't waiting, the PVC was already restored, or the network key in the cluster Secret differs from
   the one in the old config. The script prints only MATCH or MISMATCH, never the key. It copies the database, state
   and coordinator backup, writes a `configuration.yaml` with the key swapped for the `!secret` reference and MQTT
   pointed at the in-cluster broker, and creates the marker last:

   ```bash
   ~/dev/homelab/scripts/zigbee2mqtt-cutover/restore.sh --check
   ```

   ```bash
   ~/dev/homelab/scripts/zigbee2mqtt-cutover/restore.sh
   ```

4. Check the pod's log for a connection to the MQTT server, the 14 joined devices, and no "Configuration is not
   consistent" error. Toggle a Zigbee device from Home Assistant. Then confirm the key didn't get written into the
   PVC's config (this should print `1`):

   ```bash
   kubectl -n zigbee2mqtt exec deploy/zigbee2mqtt -- grep -c "network_key: '!secret network_key'" /app/data/configuration.yaml
   ```

   Home Assistant needs no change, since it only talks to MQTT.
5. After a few days of everything behaving, delete `~/docker/zigbee2mqtt/` on rpi5-1. It holds the old data and the
   network key in plaintext. Until then it's the rollback: revert the PR and restore the Compose service (the restore
   script never modifies it).

## matter-server (migrated from Docker Compose, 2026-10-01)

The Matter controller Home Assistant's Matter integration talks to: python-matter-server until 2026-10-30, then the
matter.js rewrite (see [Moving to matterjs-server](#moving-to-matterjs-server)). Deployed as
[`apps/matter-server/`](apps/matter-server/application.yaml) → [`manifests/matter-server/`](../manifests/matter-server/).

- **Host network.** Matter discovers devices with mDNS multicast and talks to them over IPv6, and neither crosses the
  pod network, so the pod runs with `hostNetwork: true` (the Compose version used `network_mode: host`). The namespace is
  labeled `pod-security.kubernetes.io/enforce: privileged` because Talos enforces `baseline`, which blocks host
  networking. The container itself runs non-root with all capabilities dropped.
- **What it relies on.** The UniFi gateway's mDNS proxy reflects the IoT and Cloud IoT VLANs to the Server VLAN (all
  VLANs, all services, as of the migration). The workers each have a SLAAC ULA address (`fd3d:b17d:9f8e:102::/64`) on the
  Server VLAN, which is enough for Wi-Fi Matter devices. Thread devices would additionally need the node sysctl
  `net.ipv6.conf.*.accept_ra=2` (Linux ignores router advertisements on forwarding hosts otherwise) and IPv6 firewall
  rules between the Thread border routers' VLAN and Server. There are none today (the only commissioned device is a Wi-Fi
  Nest thermostat).
- **Any worker.** A shell wrapper reads the node's IPv4 default route at start and passes that interface as
  `--primary-interface`, so the pod works on a Proxmox VM (`ens18`), the mbp (`enp0s1`) or the future Pi
  worker without per-node configuration. Without the flag it binds every interface on the host, including the Cilium
  ones.
- **State is a PVC (`hexos-iscsi`, 1Gi):** the fabric JSON (commissioned nodes and the controller's identity),
  `chip_*.ini`, and the PAA certificate cache (only used by the Python server). Losing the fabric means re-commissioning every Matter device. The
  `restore` init container holds the pod until `scripts/matter-server-cutover/restore.sh` has copied the old data in,
  because starting on an empty directory would create a second, empty fabric.
- **Home Assistant** runs in the cluster, so the Service is a ClusterIP, reached at
  `ws://matter-server.matter-server.svc.cluster.local:5580/ws`. It used to be a LoadBalancer pinned to `192.168.102.133`
  and published as `matter.jakerobb.org`, while Home Assistant was still in Compose on rpi5-1 (dropped 2026-10-10). The
  server has no authentication, like Z-Wave JS.
- **Dashboard.** The built-in web dashboard on the same port is published at `https://matter.jakerobb.org` through the
  Gateway (`httproute.yaml`), forward-auth through Authelia (`matter.jakerobb.org` rule, `matter-server` namespace in the
  `ReferenceGrant`) and listed in Glance. This is why the host is back: the name is now an HTTPS route, not the old WebSocket VIP.
- **No Bluetooth.** `/run/dbus` and `apparmor=unconfined` are gone. BLE commissioning isn't available from the pod; commission
  new devices from the Home Assistant phone app, or share them from another ecosystem with a multi-admin pairing code.

### Cutover

After merging (ArgoCD syncs; the pod sits at `Init:0/1` waiting for the restore):

1. compose-deploy removes the Compose container within about 5 minutes. The thermostat is unavailable in Home Assistant
   from then until step 3 finishes.
2. On rpi5-1, dry-run the checks, then run it for real. The checks refuse to continue if the old container is still
   up, the pod isn't waiting, or the PVC was already restored. The marker that releases the pod is created last:

   ```bash
   ~/dev/homelab/scripts/matter-server-cutover/restore.sh --check
   ```

   ```bash
   ~/dev/homelab/scripts/matter-server-cutover/restore.sh
   ```

3. Check the pod log: it should print `using primary interface <name>` and load the one node. If the container fails
   to start as non-root (a permissions error on `/data` or the mDNS socket), set `runAsUser: 0` on the container and
   note why here.
4. In Home Assistant, open the Matter integration and change the server URL from `ws://localhost:5580/ws` to
   `ws://matter.jakerobb.org:5580/ws` (since replaced by the in-cluster Service URL, see above). The thermostat should
   come back as available. If it stays unavailable, check
   mDNS first: `kubectl -n matter-server logs deploy/matter-server`, and that the node holding the pod is on the
   Server VLAN's `ens18`/equivalent interface.
5. After a few days of everything behaving, delete `~/docker/matter-server/` on rpi5-1. Until then it's the rollback:
   revert the PR and restore the Compose service (the restore script never modifies it). Then Bluetooth and avahi on
   rpi5-1 can go once Home Assistant has moved too.

### Moving to matterjs-server

python-matter-server was archived in 2026-06 (8.1.2 was the last release; the 8.1.1 and 8.1.2 tags were never pushed to
ghcr, which is why Renovate never moved us past 8.1.0). Its successor is
[matter-js/matterjs-server](https://github.com/matter-js/matterjs-server), which speaks the same WebSocket API and reads
the Python data files on its first start, keeping the fabric, so the commissioned devices (the Nest thermostat and the
Level Bolt lock) should stay paired. Home Assistant needs no change: the URL is the same, and its Matter client is built from the same repo.

- **Image and command.** `ghcr.io/matter-js/matterjs-server`. The image has no `ip`, so the wrapper reads the default
  route from `/proc/net/route` and then runs the image's entrypoint (a `command:` replaces it). `--paa-root-cert-dir` and
  `--log-level-sdk` don't exist any more.
- **Dashboard.** `PRODUCTION_MODE=true` makes it derive the WebSocket URL from the page's origin. The old dashboard
  prompted for it when served at `https://matter.jakerobb.org`, because it only detected port `:5580` or HA ingress.
- **Resources.** The docs expect about twice the Python server's memory (it sat at about 190Mi), so the request is 384Mi,
  the limit 1Gi and the V8 heap capped at 768MB. The startup probe allows 5 minutes: the first start converts the data
  and interviews each node. Lower both once there are a few clean starts.
- **Renovate.** The `kubernetes` manager reads the image; `renovate.json` limits it to stable `X.Y.Z` tags (it publishes
  nightly `-alpha` tags) and a weekly Monday-morning schedule, since it releases every day or two. The daily upgrade
  checker merges it, after a backup (see "Reviewed merges").
- **Thread (the Level Bolt lock, node 7).** What it needs is on the nodes, not in the server: the RA route-info
  sysctl and the static IPv6 default route in `talos/patches/workers/` (see `talos/README.md`), plus the UniFi mDNS proxy.
  Both servers use the kernel's routes, so nothing changes there. The matter.js tracker has reports of Thread nodes
  behind Apple border routers (ours is a HomePod mini) going unavailable for hours until the server restarts (an
  Apple BR on a flaky Wi-Fi link was the cause in
  [#1161](https://github.com/matter-js/matterjs-server/issues/1161); open
  [#1084](https://github.com/matter-js/matterjs-server/issues/1084) is similar). If the lock sticks at unavailable
  after the move, restart the pod first (`kubectl -n matter-server rollout restart deploy/matter-server`), then check the
  border router's Wi-Fi link.
- **Not carried over.** `ping` in the image relies on a file capability, which `allowPrivilegeEscalation: false` and
  dropped capabilities prevent, so the dashboard's node ping may not work. Nothing else depends on it.

#### Cutover

1. Before merging, back up the data (it holds the fabric's private keys, so keep it off the repo). On rpi5-1:

   ```bash
   umask 077; mkdir -p ~/backups; kubectl -n matter-server exec deploy/matter-server -c matter-server -- tar -C /data -cf - --exclude=lost+found --exclude=credentials . > ~/backups/matter-server-data-pre-matterjs-$(date +%Y%m%d-%H%M%S).tar
   ```

2. Merge. ArgoCD syncs, the `Recreate` strategy stops the Python pod before the new one starts (two controllers must never
   share a fabric), and the thermostat is unavailable in Home Assistant until the new server has reconnected.
3. Watch the log. The first start migrates the data, logs an error that no device addresses are known (expected), then
   interviews the node:

   ```bash
   kubectl -n matter-server logs -f deploy/matter-server
   ```

   It should print `using primary interface <name>`. In Home Assistant, the Matter integration should reconnect on its
   own and the thermostat come back as available. If the pod is `OOMKilled`, raise the limit and `NODE_OPTIONS` together.
4. Roll back by reverting the PR (the Python image reads the same files, because the new server keeps the fabric JSON up
   to date), or, if the files look wrong, by restoring the tarball into the PVC before starting the old image.
5. After a week or so of normal behavior, delete the `credentials/` directory on the PVC (the Python PAA cache) and the
   backup tarball.

## homeassistant (migrated from Docker Compose, 2026-10-01)

Home Assistant Core, 2026.9.4 (the version Compose ran; bump it after the move, not during). Deployed as
[`apps/homeassistant/`](apps/homeassistant/application.yaml) → [`manifests/homeassistant/`](../manifests/homeassistant/).

- **Host network.** HomeKit bridges (about nine, ports 21064–21076, advertised over mDNS), and discovery of Apple TV,
  HEOS, Denon (SSDP), Lutron, ESPHome, WLED, Nanoleaf, SMLIGHT and the printer all use LAN multicast, which doesn't cross
  the pod network. The namespace is labeled `pod-security.kubernetes.io/enforce: privileged` for the same reason as
  matter-server. The gateway's mDNS proxy doesn't necessarily cover SSDP, so check the Denon after the move.
- **Any worker.** No node affinity. HomeKit controllers find bridges by mDNS service name, not IP, so a reschedule should
  cost a few minutes of "No Response" in Apple Home. Not tested yet; if it turns out to be a problem, add an affinity.
- **Root, default capabilities.** The official image's s6 init needs root (Compose ran it that way). `privileged`,
  `/dev/ttyAMA0` and `/dev/serial0` (the Pi's UART, for an integration that never worked), and `/run/dbus` (Bluetooth,
  unused) are gone. So is the `OFFICE_UPS_NUT_PASSWORD` variable: the NUT integration keeps its credentials in
  `.storage/core.config_entries`, and nothing in the YAML reads it.
- **Config is a PVC (`hexos-iscsi`, 5Gi), seeded once** from the Pi's `~/docker/homeassistant`, like Z-Wave JS UI and
  Zigbee2MQTT. Home Assistant owns `automations.yaml`, `scenes.yaml`, `scripts.yaml` and `.storage` from then on, so git is
  no longer authoritative for them (`docker-compose/homeassistant/` went stale and was deleted on 2026-10-08). The seed includes
  the recorder database (~225Mi), `custom_components/` (HACS), and the Lutron key. The `restore` init container holds the
  pod until `scripts/homeassistant-cutover/restore.sh` has copied everything in, because starting on an empty `/config`
  would onboard a brand-new instance and mint new HomeKit bridge identities.
- **Backups.** A nightly CronJob (03:17) tars `/config` (minus the database, logs and caches) to a `hexos-nfs` PVC and keeps 14
  days. `.storage` is the part that matters (integration entries, HomeKit pairing identities). The job runs on the same
  node as the pod, because the config volume is ReadWriteOnce. Nothing alerts if the job fails yet. To restore: scale the
  Deployment to 0, extract a backup over `/config` from a throwaway pod, scale back up.
- **Ingress.** The route is now a normal Service → pod (`homeassistant.jakerobb.org`, still not behind Authelia: the
  companion app can't log in through it). Envoy reaches Home Assistant from a pod address instead of a node address, and
  Home Assistant answers 400 to `X-Forwarded-For` from an untrusted proxy, so the restore script adds `10.244.0.0/16` to
  `trusted_proxies` in `.storage/http` (the setting lives there, not in `configuration.yaml`).
- **Database on iSCSI.** After a HexOS outage the volume can go read-only (delete the pod). If the recorder database gets
  corrupted, delete `home-assistant_v2.db*` from the volume; it's only history.

### Cutover

Home Assistant is off from the moment the old container is removed until the new pod passes its startup probe, probably
5–10 minutes. Devices keep their last state (lights, locks, Z-Wave/Zigbee, garage door), but no automation runs in the
meantime, so don't do it with a timer-based automation mid-run. Pick a quiet daytime window.

1. Merge. ArgoCD syncs and the pod sits at `Init:0/1`. `homeassistant.jakerobb.org` returns 503 from now until the pod
   is ready (the old Home Assistant is still reachable at `http://192.168.102.2:8123`).
2. compose-deploy removes the Compose container within about 5 minutes. On rpi5-1, dry-run the checks, then run it for
   real. `--wait` polls (up to 10 minutes) until the container is gone and the pod is waiting. The marker that releases
   the pod is created last:

   ```bash
   ~/dev/homelab/scripts/homeassistant-cutover/restore.sh --check
   ```

   ```bash
   ~/dev/homelab/scripts/homeassistant-cutover/restore.sh --wait
   ```

3. Watch the pod: `kubectl -n homeassistant logs -f deploy/homeassistant`. Startup takes a few minutes. If the container
   fails on permissions or s6 init, that's the `securityContext` (see the comments in `deployment.yaml`).
4. Verify:
   - `https://homeassistant.jakerobb.org` loads and logs in (a 400 means `trusted_proxies` didn't take).
   - The integrations with credentials or pairing come back: Matter (thermostat), Z-Wave JS, MQTT, NUT (`nut.lan`
     must resolve from the pod), Lutron, UniFi Protect, TP-Link, AC Infinity, HEOS, Denon (SSDP), the three Apple TVs.
   - Every HomeKit bridge shows up in Apple Home without re-pairing. If Home Assistant advertises on `cilium_host`
     or `lxc*` addresses, pick the right adapter in Settings → System → Network.
   - The companion app reconnects, and one automation fires.
   - Run the backup once: `kubectl -n homeassistant create job --from=cronjob/homeassistant-backup ha-backup-test`.
5. After a week of stable behavior, delete `~/docker/homeassistant/` on rpi5-1 (done; see [Old Compose data removed from rpi5-1](../docs/todo/done/old-compose-data-removed-from-rpi5-1.md)). Until then it's
   the rollback: revert the PR and restore the Compose service (the restore script never modifies the old directory).
   Anything changed in the new instance since the cutover is lost on rollback.

## scrypted (migrated from Docker Compose, 2026-10-01)

Scrypted, v0.147.0-noble-full (the version Compose ran; bump it after the move, not during). It exposes two UniFi
cameras (Doorbell, Garage) to HomeKit, with HomeKit Secure Video, through the `unifi-protect`, `prebuffer-mixin`,
`snapshot`, `webrtc` and `homekit` plugins. HKSV is a requirement, which is why this wasn't replaced by Home
Assistant's UniFi Protect + HomeKit Bridge (that streams through ffmpeg and has no HKSV). Deployed as
[`apps/scrypted/`](apps/scrypted/application.yaml) → [`manifests/scrypted/`](../manifests/scrypted/).

- **Host network.** Each camera is a HomeKit accessory on its own port, advertised over mDNS by Scrypted's built-in
  advertiser (`SCRYPTED_DOCKER_AVAHI` isn't set, so no avahi or dbus). That doesn't cross the pod network. The namespace is
  labeled `pod-security.kubernetes.io/enforce: privileged` for the same reason as Home Assistant and matter-server. Home
  Assistant is the precedent: it also runs `hostNetwork`.
- **Any worker.** No node affinity. HomeKit controllers find accessories by mDNS service name, not IP, so a reschedule
  should cost a few minutes of "No Response" in Apple Home. Not tested yet.
- **Root, default capabilities.** Same as Compose (it wasn't privileged there either). No hardware acceleration is used.
  Requests 1Gi, limit 2.5Gi; the container used about 850Mi on the Pi.
- **Data is a PVC (`hexos-iscsi`, 5Gi), seeded once** from the Pi's `~/docker/scrypted` (72Mi: `scrypted.db`, a LevelDB
  directory holding device settings, plugin state and the HomeKit pairing identities, and `plugins/`). The `restore` init
  container holds the pod until `scripts/scrypted-cutover/restore.sh` has copied it in, because an empty volume would mint
  new HomeKit identities and need both cameras re-added to Apple Home.
- **Backups.** A nightly CronJob (03:27) tars the volume to a `hexos-nfs` PVC and keeps 14 days. `scrypted.db` is open while
  the pod runs, so a live copy could be torn; treat it as a safety net. The job runs on the same node as the pod, because
  the data volume is ReadWriteOnce. Nothing alerts if the job fails yet. To restore: scale the Deployment to 0, extract a
  backup over `/server/volume` from a throwaway pod, scale back up.
- **Ingress.** `scrypted.jakerobb.org` is now a normal Service → pod route, still not behind Authelia (the app has its own
  login). Its old `lan-routes` file is gone.

### Cutover

HomeKit live view and recording for the two cameras stop from the moment the old container is removed until the new pod is
ready, probably 5 minutes. The UniFi cameras themselves keep recording to Protect. Pick a quiet window.

1. Merge. ArgoCD syncs and the pod sits at `Init:0/1`. `scrypted.jakerobb.org` returns 503 from now until the pod is
   ready (the old Scrypted is still reachable at `http://192.168.102.2:11080`).
2. compose-deploy removes the Compose container within about 5 minutes. On rpi5-1, dry-run the checks, then run it for
   real. `--wait` polls (up to 10 minutes) until the container is gone and the pod is waiting. The marker that releases
   the pod is created last:

   ```bash
   ~/dev/homelab/scripts/scrypted-cutover/restore.sh --check
   ```

   ```bash
   ~/dev/homelab/scripts/scrypted-cutover/restore.sh --wait
   ```

3. Watch the pod: `kubectl -n scrypted logs -f deploy/scrypted`.
4. Verify:
   - `https://scrypted.jakerobb.org` loads and logs in.
   - The UniFi Protect plugin reconnects and both cameras show video. Check the plugin's and the HomeKit plugin's
     settings for anything holding the Pi's address (an address override, a bind address, or a selected network
     interface); with several interfaces on a Cilium node, mDNS may need the right one pinned.
   - Both cameras appear in Apple Home without re-pairing, live view starts, and an HKSV recording is made (trigger motion
     and check Apple Home's recorded clips).
   - Run the backup once: `kubectl -n scrypted create job --from=cronjob/scrypted-backup scrypted-backup-test`.
   - If a camera's live view won't load and the log says "video codec must be h264 but is h265", set its encoding to
     Standard in UniFi Protect (Enhanced is H.265, which HomeKit can't play). That was the Garage camera's problem.
5. After a week of stable behavior, delete `~/docker/scrypted/` on rpi5-1 (done; see [Old Compose data removed from rpi5-1](../docs/todo/done/old-compose-data-removed-from-rpi5-1.md)). Until then it's the
   rollback: revert the PR and restore the Compose service (the restore script never modifies the old directory). Anything
   changed in the new instance since the cutover is lost on rollback.

## change-detection (migrated from Docker Compose, 2026-10-05)

changedetection.io plus the headless Chromium it uses for pages that need JavaScript. Deployed as
[`apps/change-detection/`](apps/change-detection/application.yaml) →
[`manifests/change-detection/`](../manifests/change-detection/). Two Deployments in one namespace
(`change-detection`, Pod Security `restricted`): `change-detection` (the app, 0.60.8) and `browserless`
(`ghcr.io/browserless/chromium`, v2.57.0).

- **Watches.** Three: the changedetection.io changelog (plain HTTP), `ui.com/us/en/whats-new` and
  `smarthomeshop.io`'s UltimateSensor (both through the browser). The 30 UniFi store watches were not migrated;
  [restock-radar](#restock-radar-new-deployed-2026-10-05) replaced them.
- **Browserless is locked down.** It has no token, so the network is the control: a ClusterIP Service, ingress from the
  `change-detection` pod only, and egress to public addresses on 80/443 only (private ranges excluded, so it can't be
  used to reach the LAN or the cluster). This closes the old "Secure browserless" item, where it listened on
  `0.0.0.0:3000` on the Pi. Concurrency is 3 (it was 10, for the store watches), `/dev/shm` is a 512Mi memory-backed
  emptyDir, and the memory limit is 2Gi. Add a `TOKEN` (ExternalSecret) if anything else ever needs to reach it.
- **Auth.** Forward-auth through Authelia (the `changedetection.jakerobb.org` rule already existed for the `lan-routes`
  version; the namespace was added to the ReferenceGrant). Nothing listens on the Pi any more, which closes "Secure
  ChangeDetection". The app has no password of its own (it never did on Compose); set one in Settings if you want a
  second layer.
- **Data is a PVC (`hexos-iscsi`, 2Gi), seeded once** from the Pi's `~/docker/change-detection`: the settings file (API key,
  notification URL), and the three remaining watches' directories with their snapshot history and
  screenshots (the rest of the 16Mi was the store watches). So the app owns its config afterward and UI edits survive;
  git isn't authoritative, and nothing secret is in the repo. The `restore` init container holds the pod until
  `scripts/change-detection-cutover/restore.sh` has copied it in, because an empty volume would start a fresh instance with no watches.
  `docker-compose/change-detection/` (the stale watch list, which held a Home Assistant token
  for a notification target that no longer exists, and the SOPS copy of the API key) is gone from the repo.
- **Notifications** go to ntfy (global notification URL). The cutover script repoints it from
  `https://ntfy.jakerobb.org` to the in-cluster Service, `ntfy.ntfy.svc:8080`, which is what the network policy allows.
- **Backups.** A nightly CronJob (03:27) tars the datastore to a `hexos-nfs` PVC and keeps 14 days. It runs on the same
  node as the pod, because the data volume is ReadWriteOnce. Nothing alerts if the job fails yet. To restore: scale the
  Deployment to 0, extract a backup over `/datastore` from a throwaway pod, scale back up.
- **Network policy.** Default-deny, plus: the Gateway to :5000; app to DNS, browserless:3000, ntfy:8080 and public
  80/443; browserless to DNS and public 80/443.

### Cutover

The three watches are paused from the moment the old container is removed until the new pod is ready, a few minutes.
Nothing else depends on it.

1. Merge. ArgoCD syncs and the pod sits at `Init:0/1`. `changedetection.jakerobb.org` returns 503 from now until it's
   ready.
2. compose-deploy removes both Compose containers within about 5 minutes. On rpi5-1, dry-run the checks, then run it for
   real. `--wait` polls (up to 10 minutes) until the old container is gone and the pod is waiting. The marker that
   releases the pod is created last:

   ```bash
   ~/dev/homelab/scripts/change-detection-cutover/restore.sh --check
   ```

   ```bash
   ~/dev/homelab/scripts/change-detection-cutover/restore.sh --wait
   ```

3. Verify:
   - `https://changedetection.jakerobb.org` loads behind Authelia.
   - Three watches, each with its old history.
   - Recheck all three. The two browser watches should fetch through `browserless` without errors.
   - Send a test notification (Settings, Notifications) and confirm it arrives in the ntfy `changedetection` topic.
   - `nc -zv 192.168.102.2 3000` from another machine is refused, and so is `:5000`.
   - Run the backup once: `kubectl -n change-detection create job --from=cronjob/change-detection-backup change-detection-backup-test`.
4. After a week of stable behavior, delete `~/docker/change-detection/` on rpi5-1 (done; see [Old Compose data removed from rpi5-1](../docs/todo/done/old-compose-data-removed-from-rpi5-1.md)). Until then it's
   the rollback: revert the PR and restore the Compose services (the restore script never modifies the old directory).
   Anything changed in the new instance since the cutover is lost on rollback.

## keystone (new, deployed 2026-12-03)

[Keystone](https://github.com/seeARMS/keystone) is a virtual UniFi Protect **AI Key**: the UNVR adopts it like
Ubiquiti hardware, and local models provide Find Anything search (CLIP embeddings in pgvector) and AI event captions (a
vision LLM). It's a trial. Deployed as [`apps/keystone/`](apps/keystone/application.yaml) →
[`manifests/keystone/`](../manifests/keystone/), with the dashboard at `keystone.jakerobb.org`.

- **Bare manifests.** Upstream ships only a Docker Compose file (and an Unraid template), no chart. Its two services
  (`keystone` and `keystone-postgres`, both `network_mode: host`) become one pod, with PostgreSQL as a native sidecar
  whose startupProbe stands in for Compose's `depends_on: service_healthy`. Images are upstream's multi-arch GHCR
  builds, pinned by version tag and digest, which Renovate updates together (the `keystone` group in
  `renovate.json`). From 2026-12-03 to 2026-12-08 both ran a commit build, `sha-f886e1b`, for the Security VLAN
  discovery fix (seeARMS/keystone#47), which Renovate couldn't track.
- **Its own address on the Server VLAN** (since the move off Multus; see [Moving Keystone off Multus](#moving-keystone-off-multus)).
  Protect connects to Keystone on 8080 (adoption) and 5432 (the Find Anything database), both at `192.168.102.134`, a
  LoadBalancer Service ([`service-lb.yaml`](../manifests/keystone/service-lb.yaml)). Keystone dials Protect on
  7442-7444. The Service uses `externalTrafficPolicy: Local` so that Keystone and PostgreSQL see the UNVR's real address,
  the only one they accept. That works with L2 announcements from Cilium 1.20.2 on.
- **UniFi firewall rules.** The UNVR is on the Security VLAN, so the gateway has to allow:
  - `192.168.39.2` and `192.168.39.3` to `192.168.102.134`, TCP 8080 and 5432.
  - The workers (`192.168.102.31`, `.34`, `.35`, `.36`) to `192.168.39.3`, TCP 7442-7444, plus UDP 1024-65535 for
    adoption. The UDP rule can be off the rest of the time.

  UniFi's intrusion prevention can still drop the 5432 connection (signature 2010939, "Suspicious inbound to PostgreSQL
  port 5432"). Captions then work but Find Anything finds nothing. Suppress that signature for `192.168.102.134`, then
  restart Keystone.
- **Adoption across VLANs.** Protect finds an AI Key with a UDP 10001 broadcast, which doesn't cross VLANs, and it has no
  adopt-by-IP option. `keystone announce` (upstream since 0.1.5) sends Protect the address directly. It's needed once
  per adoption, not after restarts. From 2026-12-03 until the move, Keystone was on the Security VLAN itself through
  [Multus](#multus-added-2026-12-03), because that command didn't exist yet.
- **Which node.** It prefers `talos-worker-studio`, then `talos-worker-1`, then any other worker. Draining the Studio
  moves it, with a short outage while the volumes re-attach. Kubernetes doesn't move it back by itself: the
  [descheduler](apps/descheduler/application.yaml) does, at 03:30, or right away if you run it by hand:

  ```bash
  kubectl create job -n descheduler --from=cronjob/descheduler descheduler-manual-$(date +%s)
  ```

  If the Studio dies without a drain, expect over 10 minutes: 5 before Kubernetes gives up on the node, then about 6
  before it detaches the volumes. While the whole Mac is off, captions fail wherever the pod is, because Ollama runs there.
- **AI Key only.** Keystone's virtual AI Port (ONVIF cameras, port 443) is off; there's a real AI Port. With it off, every
  port is above 1024, so the container keeps `allowPrivilegeEscalation: false`; see the comment in
  `deployment.yaml` for what enabling it would need.
- **The UNVR has two addresses**, `.2` and `.3`. pg_hba allows Protect's login from both (the initdb script took a list;
  `.2` was added to the live `pg_hba.conf` by hand). Keystone itself takes only one controller address (`.3`): if its
  log says "Rejected … from non-controller peer 192.168.39.2", switch `controller.host` to `.2`.
- **Vision model: Ollama on the Mac Studio host**, not in the cluster. The Studio worker VM has no GPU, so in-cluster
  inference would be CPU-only. Ollama (Homebrew) runs natively on macOS (Metal) at `192.168.102.22:11434`, under its
  own LaunchAgent, [`scripts/studio-ollama/com.jakerobb.ollama.plist`](../scripts/studio-ollama/com.jakerobb.ollama.plist),
  not `brew services`: brew rewrites its plist on every start, so `OLLAMA_HOST` never stuck and Ollama stayed on
  127.0.0.1. It's a per-user agent, so it only runs once jakerobb is logged in. A vision request from the Studio node
  worked on 2026-12-03 (9s with a cold model load). If Ollama is down, captions fail but search and adoption keep
  working.
- **Model: `qwen3.5:27b`** (since 2026-12-04; ~20 GB loaded). The first night ran `qwen3.5:9b`, which was fast
  (~2.5s per 3-frame caption) but kept misreading the gravel driveway as lawn. The 27b loads in ~14s cold, which
  `keep_alive: 30m` mostly hides, well inside Keystone's 75s `timeout_seconds`. To go back, set `model:` in
  `configmap.yaml` and restart the Deployment. Scene context could go in `vision.custom_prompt`, but it *replaces*
  upstream's whole system prompt rather than appending, so it's unused for now.
- **Faces, license plates, speech-to-text and face enhancement are on** (since 2026-12-07), all on the pod's CPU:
  SCRFD + ArcFace (`faces`), YOLOX-S + fast-plate-ocr (`lpr`, the US-trained detector), Whisper base int8 (`stt`)
  and GFPGAN v1.4 (`enhance`, unloaded after 5 idle minutes). Models download into `keystone-state` on first use.
  Memory limit went from 4Gi to 6Gi for them. Each also has to be switched on in Protect, under Settings →
  Intelligence or the camera's Legacy Camera Enhancement.
- **Storage.** Two `hexos-iscsi` PVCs: `keystone-state` (10Gi: device identity, pinned Protect certs, rotated
  credentials, `activity.sqlite3`, ~1.6 GB of models) and `keystone-pgdata` (5Gi). No backup CronJob yet: losing state
  means re-adopting, and Protect can rebuild the embeddings with retroactive processing. Add one if it graduates
  from a trial.
- **Auth.** The dashboard has no login of its own, so the route uses Authelia forward-auth (`two_factor`).
- **Secret.** `keystone-postgres` (ESO, from the `keystone-postgres` Secure Note's `admin-password` field) is the
  PostgreSQL superuser password. pg_hba allows it only from localhost. Postgres reads it only at first initdb.

### Setup

1. Create the `keystone-postgres` Secure Note in `homelab-k8s` with a concealed `admin-password` field (1Password's
   generator; letters and digits are safest). Without it the pod waits in `CreateContainerConfigError`.
2. On the Mac Studio, install Ollama, pull the model, and run it from the repo's LaunchAgent (listening on the LAN):

   ```bash
   brew install ollama
   ```

   ```bash
   cp scripts/studio-ollama/com.jakerobb.ollama.plist ~/Library/LaunchAgents/ && launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.jakerobb.ollama.plist
   ```

   ```bash
   ollama pull qwen3.5:27b
   ```

   Don't also run `brew services start ollama`; both would want port 11434. After `brew upgrade ollama`, restart it
   with `launchctl kickstart -k gui/$(id -u)/com.jakerobb.ollama`. Allow incoming connections if macOS asks. Check
   from the jump box: `curl http://192.168.102.22:11434/api/tags`.
3. The UniFi firewall rules above.
4. Tell Protect where Keystone is. On the UNVR, find Protect's discovery port: the number after `192.168.39.3:` (or
   `*:`) in the output. It changes whenever Protect restarts, so look it up each time.

   ```bash
   ss -ulpn | grep unifi-protect
   ```

   On the jump box, with that number in place of `PORT`:

   ```bash
   kubectl -n keystone exec deploy/keystone -c keystone -- keystone announce --port PORT
   ```

   If no AI Key shows up in Protect → UniFi Devices within a minute or two, the source port may be why. Real devices send
   from UDP 10001, and Cilium rewrites that to a random port on the way out of the pod. Upstream's reports disagree on
   whether Protect cares. This sends the same packet from the jump box, from port 10001 (set `PORT` in the first line; the
   UniFi rule must allow the jump box, `192.168.102.2`, too):

   ```bash
   PORT=0
   kubectl -n keystone exec -i deploy/keystone -c keystone -- python3 - <<'EOF' > /tmp/keystone-announce.hex
   import os, keystone.cli as c, keystone.discovery as d
   cfg = c._load_cli_config(os.environ["KEYSTONE_CONFIG"])
   dev = cfg.device
   mac, adopted = c._read_persisted_device_state(cfg.state_dir, dev.mac)
   info = {"mac": mac, "type": dev.model, "sysid": dev.sysid, "version": dev.firmware_version, "uptime": 1}
   print(d.build_discovery_response(info, ip=dev.advertise_ip, hostname=dev.hostname, adopted=adopted, command=0).hex())
   EOF
   python3 - "$PORT" <<'EOF'
   import socket, sys
   s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
   s.bind(("", 10001))
   s.sendto(bytes.fromhex(open("/tmp/keystone-announce.hex").read()), ("192.168.39.3", int(sys.argv[1])))
   EOF
   ```

5. In UniFi Protect → UniFi Devices, adopt the AI Key (factory credentials `ubnt` / `ubnt`; Protect rotates
   them). Then enable AI features under Protect → Settings → Intelligence. Find Anything needs Protect 7.3+.

### Moving Keystone off Multus

One-time steps to go from the Security VLAN address (`192.168.39.4`) to `192.168.102.134`. Captions and Find Anything
are down from step 3 to step 6. `kubectl` commands run on the jump box.

1. **Firewall.** Add the UniFi rules above.
2. **Back up the search database.** Rebuilding it relies on Protect's Retroactive Processing, which upstream reports as
   broken on Protect 7.4.118 (seeARMS/keystone#449).

   ```bash
   kubectl -n keystone exec deploy/keystone -c postgres -- pg_dump -U postgres -Fc unifi-protect > ~/keystone-before-move.dump
   ```

3. **Remove the AI Key in Protect** (UniFi Devices) while Keystone is still running. Protect resets it, and Keystone keeps
   its MAC and database and waits to be adopted again. Upstream doesn't say whether Protect would follow an address change
   without this.
4. **Merge.** `keystone` and `descheduler` auto-sync. Wait for the pod to be `Ready`. Its log should say
   `IP=192.168.102.134` and `adopted=False`.
5. **Check the address from the UNVR.** Both should connect. If they don't, fix that before adopting:

   ```bash
   for p in 8080 5432; do timeout 3 bash -c "</dev/tcp/192.168.102.134/$p" && echo "$p ok" || echo "$p FAILED"; done
   ```

6. **Announce and adopt** (Setup steps 4 and 5). Then check for a new caption, and that a Find Anything search returns
   results.
7. **Test the failover.** The first command keeps new pods off the Studio, the second restarts Keystone. It should come
   up on `talos-worker-1`, still adopted, with search working:

   ```bash
   kubectl cordon talos-worker-studio
   ```

   ```bash
   kubectl -n keystone delete pod -l app.kubernetes.io/name=keystone
   ```

   ```bash
   kubectl -n keystone get pod -o wide
   ```

   Then uncordon the Studio and run the descheduler (the command under "Which node" above). Keystone should move back:

   ```bash
   kubectl uncordon talos-worker-studio
   ```

8. After a few stable days, [remove Multus](../docs/todo/ready/remove-multus-and-the-studios-security-vlan-nic.md).

To roll back before then: remove the AI Key in Protect again, revert the PR, and adopt it. Protect will discover it by
itself at `192.168.39.4`.

## math-facts (new, deployed 2026-12-07)

A timed math facts flash card game for the kids, from
[math-facts](https://github.com/jakerobb/math-facts). Deployed as
[`apps/math-facts/`](apps/math-facts/application.yaml) →
[`manifests/math-facts/`](../manifests/math-facts/), at
`https://mathfacts.jakerobb.org` (no hyphen in the hostname; the app,
namespace and image are `math-facts`).

- **Static files, no backend.** The image is the built site in
  nginx-unprivileged (uid 101, port 8080, `/healthz` answered by nginx). The
  game keeps settings and best scores in the browser's `localStorage`, so
  there's no PVC and nothing to back up: a different browser or device starts
  its records over. Stateless, so `RollingUpdate`; `/tmp` is an emptyDir
  because the root filesystem is read-only and nginx writes its pid and temp
  files there.
- **Bare manifests**, like searxng: it's our own image, there's no chart.
- **Auth:** Authelia forward-auth (`two_factor`), the same pattern as
  restock-radar and Glance: an HTTPRoute with the `ExternalAuth` filter, a rule
  in Authelia's `access_control`, and this namespace in the `authelia`
  ReferenceGrant. The app has no login of its own. Whoever plays needs an
  Authelia account.
- **NetworkPolicy:** the Gateway in on 8080 and nothing out, not even DNS.
- **Updates:** the app repo's `docker-publish.yml` pushes
  `jakerobb/math-facts:<UTC timestamp>` on merge and dispatches
  `renovate-on-publish.yml` here; the image bump PR auto-merges under the
  tier 1 rule for `jakerobb/*` images, like the other apps. The repo is in the
  Renovate CronJob's list, so its own dependencies are kept current too.
- **Monitoring:** the hostname is in the blackbox `gateway-routes` probe. No
  ServiceMonitor: nginx exports no metrics, and there's nothing app-level to
  watch.

## jakerobb-dev-beta (new, deployed 2026-12-22)

The beta of [jakerobb.dev](https://github.com/jakerobb/jakerobb-dev): what's on that repo's `main`, before it goes to
the real site. Deployed as [`apps/jakerobb-dev-beta/`](apps/jakerobb-dev-beta/application.yaml) →
[`manifests/jakerobb-dev-beta/`](../manifests/jakerobb-dev-beta/), at `https://beta.jakerobb.org`. The real site isn't in
the cluster: it's in a Cloudflare R2 bucket, set up in
[`terraform/cloudflare/jakerobb-dev-site.tf`](../terraform/cloudflare/jakerobb-dev-site.tf).

- **Same shape as [math-facts](#math-facts-new-deployed-2026-12-07):** static files in nginx-unprivileged, bare
  manifests, Authelia `two_factor` in front, a NetworkPolicy with nothing out, image bumps by Renovate, and a blackbox
  probe on the hostname.
- **Going live:** the corner of each page shows the version. That repo's **Promote to live** workflow takes one and copies
  the site out of its image to R2, without rebuilding it. If you forget,
  [promote-reminder](../manifests/promote-reminder/README.md) sends an ntfy reminder after a day.
- **Two parts come from elsewhere.** The car calculators and the network designer are built from their own repos, and the
  browser loads them from `https://apps.jakerobb.dev`. This site uses their `beta` releases and the real one uses `live`.
  If only those pages are broken, look there.
- **Photos** come from `https://media.jakerobb.dev`, the same as on the real site.

## Multus (added 2026-12-03)

[Multus](https://github.com/k8snetworkplumbingwg/multus-cni) v4.3.2 (thick plugin) lets a pod have more than one
network interface. Cilium stays every pod's default network; Multus adds the interfaces a pod asks for in its
`k8s.v1.cni.cncf.io/networks` annotation, from a NetworkAttachmentDefinition. **Nothing uses it any more.** It was for
Keystone's Security VLAN interface, and stays only as a rollback until it's
[removed](../docs/todo/ready/remove-multus-and-the-studios-security-vlan-nic.md). Deployed as [`apps/multus/`](apps/multus/application.yaml) →
[`manifests/multus/`](../manifests/multus/), upstream's `multus-daemonset-thick.yml` with the changes listed in
`daemonset.yaml`, in `kube-system`.

- **Only on `talos-worker-studio`.** The DaemonSet has a nodeSelector, so the other nodes keep Cilium as their only CNI.
- **Cilium `cni.exclusive: false`** ([`talos/cilium/values.yaml`](../talos/cilium/values.yaml)). By default Cilium
  renames every other CNI config away (`*.cilium_bak`), which would silently disable Multus's `00-multus.conf`. It
  takes effect when each agent restarts.
- **No extra CNI plugins.** Talos ships `bridge` and `host-local`, which the Keystone attachment used. Talos doesn't
  ship `macvlan`, hence a Talos bridge rather than macvlan.
- **CRD by hand.** The NetworkAttachmentDefinition CRD is in [`manifests/multus-crds/`](../manifests/multus-crds/), outside
  any Application (blanket CRD rule).
- **Removing it.** Deleting the DaemonSet leaves `/etc/cni/net.d/00-multus.conf` on the node, which the kubelet keeps
  using, so new pods there fail. Delete that file first (a privileged pod with the hostPath; Talos has no shell).

### Rollout (Keystone's Security VLAN)

Run `kubectl` and `talosctl` on the jump box. Steps 1-4 happen before merging.

1. **Mac VLAN interface** (done 2026-12-03): `sudo networksetup -createVLAN Security en0 2` (it got a DHCP lease on
   the Security VLAN, proving the tagged VLAN reaches the port), then IP off for it, so the Mac itself isn't on that
   VLAN:

   ```bash
   sudo networksetup -setv4off "Security Configuration"
   ```

   ```bash
   sudo networksetup -setv6off "Security Configuration"
   ```

2. **The bridge first**, before the NIC exists (Talos accepts a bridge naming a link it doesn't have yet):

   ```bash
   talosctl patch machineconfig -n 192.168.102.36 -p @talos/patches/studio-security-vlan.yaml --mode=no-reboot
   ```

   Order matters. Talos runs DHCP on any physical link its config doesn't mention, even with another interface listed.
   On 2026-12-03 the NIC came up first, got a Security VLAN lease (`192.168.39.7`) and a default route via
   `192.168.39.1`, which kept Talos from installing the normal one via `enp0s2`. Time sync then failed, the kubelet
   sat at "Waiting for time sync", and the node stayed `NotReady` until this patch made `enp0s8` a bridge port.
3. **The VM's second NIC.** Drain the node, then on the Mac, from a checkout of this branch, reinstall the VM's
   LaunchDaemon (it restarts the VM):

   ```bash
   kubectl drain talos-worker-studio --ignore-daemonsets --delete-emptydir-data --timeout=300s
   ```

   ```bash
   ./scripts/studio-worker/install.sh
   ```

   When the node is `Ready`, confirm the NIC is in the bridge and the node has no address on it (the second command's
   output should be empty), then `kubectl uncordon talos-worker-studio`:

   ```bash
   talosctl -n 192.168.102.36 get links | grep -E 'enp0s8|br-sec'
   ```

   ```bash
   talosctl -n 192.168.102.36 get addresses | grep -E 'br-sec|enp0s8'
   ```

   QEMU bridged `vlan0` fine on 2026-12-03. If it ever won't start, `/var/log/talos-worker-studio.log` says why;
   reinstall from `main` to roll back. Until this branch merges, host-deploy alerts that the installed launcher and plist
   don't match `main`; that's expected, and clears on merge.
4. **The CRD:** `kubectl create -f manifests/multus-crds/`.
5. **Merge.** `multus` and `keystone` auto-sync. Cilium is manual: Sync it in ArgoCD, then restart the Studio's agent so
   it reads `cni.exclusive: false`, then Multus (to rewrite its config in case Cilium renamed it), then Keystone:

   ```bash
   kubectl -n kube-system delete pod -l k8s-app=cilium --field-selector spec.nodeName=talos-worker-studio
   ```

   ```bash
   kubectl -n kube-system delete pod -l name=multus
   ```

   ```bash
   kubectl -n keystone delete pod -l app.kubernetes.io/name=keystone
   ```

6. **Check:**
   - `talosctl -n 192.168.102.36 ls /etc/cni/net.d` shows `00-multus.conf` (not `.cilium_bak`).
   - Cilium still uses only `enp0s2` on the node: `cilium-dbg status` in the Studio's agent, `KubeProxyReplacement` line.
   - Keystone's log says it's ready with `IP=192.168.39.4`, and its discovery line advertises `192.168.39.4`.
7. Adopt in Protect (Setup step 4), then delete the old "Allow NVR to talk to Keystone" UniFi firewall rule.

## Unbound (in-cluster copy, deployed 2026-09-29)

A second Unbound, running in the cluster alongside the Compose one on rpi5-1.
Compose's stays, and DHCP can point at both while they run in parallel.
Deployed as [`apps/unbound/`](apps/unbound/application.yaml) →
[`manifests/unbound/`](../manifests/unbound/).

- **Two replicas on different workers.** A hard (`required`) pod
  anti-affinity on `kubernetes.io/hostname`, plus a PodDisruptionBudget of
  `minAvailable: 1`. With required anti-affinity a rolling update can't surge
  a third pod, so the strategy is `maxSurge: 0, maxUnavailable: 1`. If only
  one worker is up, the second replica stays Pending rather than doubling up.
- **The address to hand out is `192.168.102.130`.** A LoadBalancer Service
  with the IP pinned via `lbipam.cilium.io/ips`, on both UDP and TCP 53, and
  announced by the catch-all L2 policy (either worker can hold it). `.128` is
  the Gateway and `.129` is NetworkOptimizer.
- **Clients appear as node IPs.** L2 announcements can't do
  `externalTrafficPolicy: Local`, so a query that lands on a node without a
  local pod is SNATed on its way to the other one. `local.conf` allows all of
  `192.168.0.0/16`, so nothing breaks, but Unbound's own logs can't say which
  client asked.
- **One config, two copies.** `manifests/unbound/local.conf` is a copy of
  `docker-compose/unbound/custom.conf.d/local.conf`, since ArgoCD can't read
  files outside the app's directory. Both files say so in a header comment.
  Clients don't reliably fail over in DHCP-list order, so the two resolvers
  must answer identically. Change both together. The copy goes away when
  Compose's Unbound retires or is replaced with a generated file.
- **Negative answers are cached for 60s at most** (`cache-max-negative-ttl`,
  added 2026-12-05). Without the cap, Unbound keeps an NXDOMAIN for the
  zone's SOA minimum: 30 minutes for `jakerobb.org`. A new HTTPRoute is live
  about 40s before external-dns creates its record, so a lookup in that gap
  (the blackbox probe, a browser) broke the name for half an hour.
  `proxmox.jakerobb.org` hit this on its first deploy and needed
  `unbound-control -s /var/unbound/unbound.ctl flush <name>` on every
  instance: `docker exec unbound …` on rpi5-1, and
  `kubectl -n unbound exec <pod> -- …` for each pod.
- **Capabilities.** The image starts as root, binds :53, chroots to
  `/var/unbound` and drops to its `unbound` user. The pod drops ALL
  capabilities and adds back `NET_BIND_SERVICE`, `SETUID`, `SETGID`,
  `SYS_CHROOT` and `DAC_OVERRIDE`. The first deploy omitted `DAC_OVERRIDE`
  and crash-looped with `Cannot bind local socket /var/unbound/unbound.ctl
  (Permission denied)`, because `/var/unbound` belongs to the `unbound` user
  and root can't write there without it.
- **Not done yet:** the Talos nodes' own resolvers must stay off this IP
  (they need DNS to pull the Unbound image); see
  [`../talos/patches/nameservers.yaml`](../talos/patches/nameservers.yaml).

## Docs site (added 2026-09-28)

`docs.jakerobb.org` renders this repo's Markdown as a searchable site with
[MkDocs Material](https://squidfunk.github.io/mkdocs-material/). Deployed as
[`apps/docs/`](apps/docs/application.yaml) →
[`manifests/docs/`](../manifests/docs/). The site config is in
[`docs-site/`](../docs-site/mkdocs.yml).

- **Content comes from all over the repo.** Every `*.md` file is a page, where
  it already lives (`README.md`, `argocd/README.md`, `docs/*.md`,
  `docs/todo/*/*.md`, ...). A small MkDocs hook
  ([`docs-site/hooks/repo_docs.py`](../docs-site/hooks/repo_docs.py)) adds them
  to the build, since MkDocs otherwise only reads a single `docs_dir`. The
  same hook adapts GitHub-flavored Markdown for Python-Markdown: links to
  YAML, scripts and directories become GitHub links, and 2-space nested lists
  are re-indented. Nothing had to change in the existing docs for them to
  render. Heading anchors use GitHub's rules, so `#section` links work on
  both GitHub and the site.
- **Built in the pod, not in CI.** One pod has two containers sharing an
  `emptyDir`. The builder (the official `squidfunk/mkdocs-material` image)
  clones the repo, builds, and polls `main` every 5 minutes. nginx
  (`nginx-unprivileged`) serves the result. A new build is swapped in with an
  atomic symlink rename, and a failed build leaves the previous one in place.
  The alternative, an image built by GitHub Actions and pushed to a
  registry, needs a registry, push credentials, and something to bump the
  image tag in git after every docs change. Here, the only moving parts are
  two pinned public images.
- **CI checks every PR.** The `Docs site` step in
  [`lint.yml`](../.github/workflows/lint.yml) runs the same build with
  `--strict`, so a broken link, a bad `#anchor`, or a new Markdown file
  missing from `nav:` in `mkdocs.yml` fails the PR (todo items excepted:
  their nav entries are generated). CI builds with the PyPI
  package pinned in `docs-site/requirements.txt`. Renovate groups it with the
  builder image so the two stay on the same version.
- **Auth:** Authelia forward-auth (`ExternalAuth` filter), like SearXNG.
  MkDocs output is static and has no login of its own. The content is public
  on GitHub anyway, but the site follows the same rule as the other
  browser-facing `*.jakerobb.org` apps.
- **No persistent storage.** A new pod clones and builds from scratch in
  about 10 seconds, and isn't Ready until `/index.html` exists.
- **Adding a page:** write the Markdown file anywhere in the repo and add it
  to `nav:` in `docs-site/mkdocs.yml` (unless it's a todo item, whose nav
  entry is generated). To preview locally, see
  [`docs-site/README.md`](../docs-site/README.md).

## LAN routes: replacing Caddy (added 2026-09-29)

Caddy on rpi5-1 used to serve every `*.jakerobb.org` name for things outside
the cluster: the Compose apps and a few LAN devices. Those names now go
through `homelab-gateway` like everything else. Deployed as
[`apps/lan-routes/`](apps/lan-routes/application.yaml) →
[`manifests/lan-routes/`](../manifests/lan-routes/), one file per hostname.

- **Backends by IP.** Each file is a Service with no selector, a hand-written
  EndpointSlice holding the backend's fixed IP, and the HTTPRoute. Cilium's
  Gateway doesn't support `ExternalName` Services as backends, and all the
  IPs are DHCP reservations, so hard-coding them is fine. The Compose apps all
  use host networking on rpi5-1 (`192.168.102.2`).
- **ArgoCD had to stop excluding EndpointSlices.** The chart's default
  `resource.exclusions` skips `Endpoints` and `EndpointSlice`, so on the first
  sync ArgoCD created the Services and HTTPRoutes, never applied the slices,
  and still reported Synced/Healthy. Every route returned 503 ("no healthy
  upstream"). [`install/values.yaml`](install/values.yaml) now sets the
  default list minus `EndpointSlice`. It's a Helm value, so it took a manual
  `helm upgrade` (see "Upgrading ArgoCD itself"). The slices also spell out
  `protocol: TCP` and `conditions.ready: true`: the API server fills those
  in, and ArgoCD compares list items whole, so leaving them out keeps the app
  OutOfSync forever.
- **Home Assistant needs `trusted_proxies`.** Envoy sends `X-Forwarded-For`
  from a node IP, and HA answers 400 to that from an untrusted proxy. HA
  (2026.9) no longer reads `http:` from `configuration.yaml`: it migrated
  those settings into `.storage/http` (`yaml_migration_done: true`), which
  isn't captured in this repo, and a YAML `http:` block is silently ignored.
  Change it in HA's UI instead. The trusted proxies include
  `192.168.102.0/24` (the Server VLAN), replacing the old
  `192.168.102.2/32` that only covered Caddy.
- **The KVM is reached over HTTPS.** On port 80 it redirects everything to
  `https://<Host>/` and ignores `X-Forwarded-Proto`, so proxying plain HTTP
  loops (it did through Caddy too). Its factory certificate is self-signed
  for `localhost` and expired in 1979, and `BackendTLSPolicy` has no "skip
  verification" option. So the KVM serves a certificate for
  `kvm.jakerobb.org` (valid until 2036), uploaded through its UI and signed
  by a private CA made just for it. The CA's public certificate is
  [`kvm-backend-ca.yaml`](../manifests/lan-routes/kvm-backend-ca.yaml); its
  private key was deleted after signing. The KVM's certificate and key are in
  1Password. To replace the certificate, make a new CA, sign a new
  certificate, upload it, and replace the ConfigMap.
- **The Mac Studio's KVM (added 2026-12-29)** is a second GL.iNet, a Comet Q
  at `192.168.55.9`, and works the same way: `studio.jakerobb.org`, its own
  private CA ([`studio-kvm-backend-ca.yaml`](../manifests/lan-routes/studio-kvm-backend-ca.yaml)),
  and a certificate valid until 2036. The upload is in its settings under TLS
  Certificate > Custom Certificate, which takes the server certificate followed
  by the CA's, and the key. `studio.jakerobb.org` is the KVM; the Mac itself is
  `studio.lan`.
- **Proxmox and TrueNAS (added 2026-12-05).** `proxmox.jakerobb.org` goes to
  pveproxy over HTTPS on `:8006`. Its node certificate is signed by the host's
  own cluster CA and names `proxmox.lan`, so the BackendTLSPolicy trusts that
  CA ([`proxmox-backend-ca.yaml`](../manifests/lan-routes/proxmox-backend-ca.yaml),
  from `/etc/pve/pve-root-ca.pem`, valid until 2036) and checks `proxmox.lan`.
  If the Proxmox CA is ever regenerated (`pvecm updatecerts --force`), replace
  the ConfigMap. `truenas.jakerobb.org` goes to TrueNAS over plain HTTP on `:80`,
  because its HTTPS certificate is the self-signed `localhost` default. Its nginx
  redirects `/` to an absolute `http://` URL, so the route sends `/` to `/ui/`
  itself. Both hosts are on the Server VLAN with the cluster nodes, so no
  firewall rule was needed.
- **Auth.** Home Assistant, Scrypted, the UniFi gateway, the KVMs, Proxmox and
  TrueNAS keep their own logins and skip forward-auth. Home Assistant has to, since its phone
  app can't do an Authelia login. Everything else gets the `ExternalAuth`
  filter. Grafana's and VictoriaLogs' routes were here too until 2026-10-01,
  when the Compose observability stack was retired. InfluxDB's route was here
  until 2026-09-29, when it moved to NetworkOptimizer's own instance.
- **IoT VLAN firewall.** `rack-led` and `modbus-relay` are on the IoT VLAN
  (`192.168.62.0/24`); `kvm` moved to Cloud IoT (`192.168.55.0/24`, at
  `192.168.55.8`) on 2026-11-09 so it can fetch firmware updates, and needs
  the same allow rule there. `studio-kvm` is on Cloud IoT too, and all seven
  nodes could already reach it on 2026-12-29. For the IoT VLAN, UniFi's
  firewall allowed rpi5-1 in but not the cluster nodes: a test pod on every
  node (2026-09-29) timed out on all three, while rpi5-1 reached them.
  Envoy's upstream connections leave through the node's IP (masquerade), so the
  UniFi rule has to allow the node IPs
  (`.11`–`.13`, `.31`, `.32`, `.34`), not just rpi5-1.
- **DNS cutover.** Cloudflare had a wildcard `*.jakerobb.org` → `caddy.lan`
  CNAME, plus explicit `caddy.lan` CNAMEs for `gateway`, `homeassistant`,
  `modbus`, `modbus-relay`, `nut` and `scrypted`. Names that only matched the
  wildcard moved to the Gateway as soon as external-dns created their `A`
  records. The explicit CNAMEs had to be deleted by hand first, because
  external-dns won't touch records it doesn't own. Caddy was removed from
  Compose the same day, and the wildcard, `caddy.jakerobb.org` and the UniFi
  `caddy.lan` entry were deleted by hand after that.
- **When an app migrates** into the cluster, delete its file here in the same
  PR. Its own HTTPRoute takes over the hostname, and its `access_control`
  rule may move or change.

## ARC: in-cluster GitHub Actions runners (added 2026-10-03)

[Actions Runner Controller](https://github.com/actions/actions-runner-controller)
runs the `lint` workflow's job in a pod on the cluster instead of on a
GitHub-hosted runner. A 2026-10-02 benchmark of the same checks: ~23s on
`talos-worker-1` and ~39s on `talos-worker-mbp` (image cached), against ~60s
on `ubuntu-latest` and 68s on rpi5-1 (cold, with `pip install` and chart
downloads included).

- **Two Applications, both OCI charts** (`ghcr.io/actions/actions-runner-controller-charts`,
  no `oci://` in ArgoCD's `repoURL`). [`apps/arc-controller/`](apps/arc-controller/application.yaml)
  (wave 0, namespace `arc-systems`) is the controller. [`apps/arc-runners/`](apps/arc-runners/application.yaml)
  (wave 1, namespace `arc-runners`) is the scale set, plus a NetworkPolicy from
  [`manifests/arc-runners/`](../manifests/arc-runners/networkpolicy.yaml).
- **The scale set's name is the label.** Scale sets don't take a `labels:` list.
  Workflows say `runs-on: arc-runner` (`runnerScaleSetName`), and
  [`.github/actionlint.yaml`](../.github/actionlint.yaml) lists it so actionlint
  doesn't flag it as unknown.
- **Idle cost.** `minRunners: 0`, so between jobs it's the controller
  (requests 10m / 64Mi) and one listener pod (10m / 32Mi), which long-polls
  GitHub outbound. No ingress or route. Each job starts a fresh pod
  (requests 1 CPU / 1Gi, memory limit 3Gi) on an amd64 node and deletes it when
  the job ends. `maxRunners: 3`.
- **Runner image.** Jobs run in `ghcr.io/jakerobb/homelab-arc-runner`, the stock
  Actions runner plus everything `lint.yml` uses (see "Custom runner image"
  below), so a job is checkout plus the checks.
- **Isolation.** Job pods run code from PRs on a public repo, so: no
  ServiceAccount token, no privilege escalation, all capabilities dropped,
  and a NetworkPolicy allowing only DNS and non-RFC1918 egress, so they can't
  reach the LAN or the cluster. Fork PRs still need approval first (repo
  setting). Anything that needs cluster-admin or secrets stays on the
  jump-box runner ([Terraform via GitHub Actions](../docs/gha-terraform.md)),
  not here.
- **`controllerServiceAccount` is set explicitly.** The scale-set chart looks
  up the controller's ServiceAccount with Helm `lookup`, which returns nothing
  under ArgoCD, so both charts use fixed names (`arc-controller`).
- **CRDs** come from the controller chart and are applied by ArgoCD with
  `ServerSideApply=true` (they're large; same reason as kube-prometheus-stack).
  `kubeconform` skips `AutoscalingRunnerSet` because the community schema
  lags the chart.
- **Drains wait for jobs.** A PodDisruptionBudget
  ([`manifests/arc-runners/pdb.yaml`](../manifests/arc-runners/pdb.yaml))
  makes every runner pod unevictable, so `kubectl drain` (and the descheduler)
  waits for a running job to finish rather than killing it. Runner pods are
  single-use, so the pod deletes itself when the job ends and the drain carries
  on. It uses an integer `minAvailable` equal to `maxRunners`, because
  `maxUnavailable` needs a scale subresource that ARC's `EphemeralRunner`
  doesn't have; raise both together. A Talos upgrade's drain canceled a lint run
  midway before this was added (2026-12-16). Node-pressure eviction, a node crash
  or ARC deleting its own runners still bypass it.
- **Chart bumps:** controller and scale set must be on the same version.
  Renovate opens separate PRs for them, so merge both together, and read the
  release notes first: ARC's minor releases have carried breaking changes.

### A second scale set for restock-radar (added 2026-11-16)

Scale sets are bound to one repo (a personal account has no org-level pool),
so [`apps/arc-runners-restock-radar/`](apps/arc-runners-restock-radar/application.yaml)
is a second one, registered to `jakerobb/restock-radar`. Its workflows say
`runs-on: arc-runner-restock-radar`.

- **Shared with the first set:** the controller, the runner image (two image
  pins, so Renovate opens two PRs; merge them together), the `arc-github-app`
  Secret, and the NetworkPolicy (it selects every pod in `arc-runners`). The
  GitHub App must be installed on restock-radar as well; the installation ID is
  the same.
- **Its own PodDisruptionBudget**
  ([`pdb.yaml`](../manifests/arc-runners-restock-radar/pdb.yaml)), `minAvailable: 2`
  to match its `maxRunners`.
- **Different:** `maxRunners: 2`, and a shared build cache. The PVC
  [`restock-radar-ci-cache`](../manifests/arc-runners-restock-radar/pvc.yaml)
  (`hexos-nfs`, ReadWriteMany, 10Gi) is mounted at `/cache`. `AGENT_TOOLSDIRECTORY`
  points the Actions tool cache there, so `setup-go` and `setup-node` download a
  toolchain only when its version changes; `GOMODCACHE`, `GOCACHE` and
  `npm_config_cache` do the same for dependencies. restock-radar's workflows set
  `cache: false` on both `setup-*` actions, since their own caching goes through
  GitHub's cache service.
- **Trade-off:** the cache is writable by every job, including PR jobs, so a
  malicious PR could plant a binary that later runs use. Fork PRs need approval
  and the pods are cut off from the LAN, and restock-radar's publish jobs
  (registry credentials) stay on GitHub-hosted runners. If that stops being
  acceptable, drop `GOCACHE` and the tool cache first. To reset it, delete the
  PVC; a miss only costs a download.
- **Docker jobs aren't here.** The pods have no Docker and are amd64-only, and
  restock-radar's image build is multi-arch.

### Scale sets for jakerobb.dev's repos

[`apps/arc-runners-jakerobb-dev/`](apps/arc-runners-jakerobb-dev/application.yaml) is three more, for `jakerobb-dev`,
`car-calculators` and `network-designer`: `runs-on: arc-runner-<repo>`. They're one Application with the chart in it three
times, sharing a pod template, and one
[PodDisruptionBudget](../manifests/arc-runners-jakerobb-dev/pdb.yaml).

- **Only for uploads to R2** (each repo's `publish.yml`), so the Cloudflare tokens can be limited to the home IP address.
  All other jobs, including every PR's, are on GitHub-hosted runners. If the home IP changes, those jobs fail with a 403
  until the tokens' filters are updated in the Cloudflare dashboard.
- **The GitHub App must be installed on all three repos**, and each should require approval for every outside
  contributor's workflows (Settings → Actions → General): the repos are public, and a fork's PR can name any runner.
- **No cache volume,** unlike restock-radar's: these jobs hold credentials.
- **A third pin of the runner image,** so Renovate opens three PRs for a new one; merge them together.

### Custom runner image

On the stock runner image a warm lint job took ~92s, mostly setup: Node and the
Renovate package (28s), `setup-python` (17s), the docs `pip install` (~12s)
and the tool downloads. A cold one took 213s: the `actions/cache` entry for
the Renovate package is scoped to a PR's own branch (or `main`), and lint only
runs on PRs, so nothing ever seeded it for the next PR.
[`images/arc-runner/Dockerfile`](../images/arc-runner/Dockerfile) bakes all of it into the
runner image instead: Python with PyYAML, pyflakes and the mkdocs pins, Node
with `renovate`, helm, kubectl, kubeconform, shellcheck and actionlint. Tested
on an arm64 build (the Pi, nothing cached): all the lint checks together took
~21s.

- **Build.** [`runner-image.yml`](../.github/workflows/runner-image.yml) builds it on a
  GitHub-hosted runner (ARC pods have no Docker). PRs build without pushing; a
  merge to `main` pushes `ghcr.io/jakerobb/homelab-arc-runner:1.<run number>`.
  The package is public, so the cluster pulls it without a secret. amd64 only
  for now, matching the scale set's `nodeSelector`; the Dockerfile also builds
  for arm64.
- **Versions.** Tool versions are `ARG`s with Renovate annotations, and the
  scale set's tag in [`apps/arc-runners/application.yaml`](apps/arc-runners/application.yaml)
  is bumped by Renovate too. So a Dockerfile change takes two merges: one to
  publish a new tag, then Renovate's PR to use it. `renovate` itself is
  updated weekly, since each bump rebuilds the image.
- **Docs pins.** `lint.yml` still runs `pip install -r docs-site/requirements.txt`.
  It's a no-op until a PR changes the mkdocs pins, and then it installs the
  new ones (the venv is owned by the `runner` user for that reason).
- **The first job on a node** pulls the image (~2GB uncompressed).

### GitHub App and 1Password (one-time, manual)

The scale set authenticates to GitHub as a GitHub App, not a personal token.

1. GitHub → Settings → Developer settings → GitHub Apps → New. Name it
   `jakerobb-homelab-arc` (`homelab-arc` was taken), any homepage URL, webhooks off. Repository permissions:
   **Actions: read**, **Administration: read and write**, **Metadata: read**.
   Install it on **only** `jakerobb/homelab`.
2. On the App's page, note the **App ID**; generate a **private key** (a
   `.pem` download). On the installation's URL
   (`.../settings/installations/<number>`), note the **installation ID**.
3. In the `homelab-k8s` vault, create an **SSH Key** item named
   `arc-github-app` (not a Secure Note: a PEM doesn't fit a plain concealed
   field) with the `.pem` as its **private key**, plus concealed fields
   `github_app_id` and `github_app_installation_id`. The ExternalSecret reads
   the key from the field labeled `private key`. 1Password may re-serialize an
   imported RSA key as PKCS#8 (`BEGIN PRIVATE KEY`); ARC parses either format.
4. Merge. `external-secrets-config` creates the `arc-github-app` Secret in
   `arc-runners`, then the scale set registers. Until step 3 is done the
   ExternalSecret errors and the scale set stays unhealthy, but nothing else
   is affected. Force a sync if you've just added the item (command under
   [Adding or rotating a secret](#adding-or-rotating-a-secret)).

### Checking it

On rpi5-1:

```bash
kubectl -n arc-systems get pods         # controller + the scale set's listener
kubectl -n arc-runners get autoscalingrunnerset,ephemeralrunners
```

The scale set also appears under the repo's Settings → Actions → Runners.

## NetworkPolicies (added 2026-10-05)

Before this, only ArgoCD's own chart policies and the ARC runners' egress
policy existed, so any pod could reach any other pod and the LAN. Now every
app namespace is **default-deny in both directions**, with an allow-list per
app built from what each one actually talks to.

- **Where they live.** Hand-written apps carry
  `manifests/<app>/networkpolicy.yaml`. Namespaces whose workloads come from
  Helm charts (Authelia, cert-manager, External Secrets, external-dns,
  metrics-server, descheduler, ARC controller, local-path-provisioner,
  democratic-csi, `monitoring`, SigNoz, Radar) are in
  [`manifests/network-policies/`](../manifests/network-policies/), one file per
  namespace, owned by the `network-policies` Application so a chart upgrade
  can't prune them.
- **Two kinds of object.** A standard `NetworkPolicy` named `default-deny`
  does the deny. Allows are `CiliumNetworkPolicy`, because the standard kind
  can't express what this cluster needs: the Gateway, the API server, node
  IPs and the LAN are Cilium *entities* (`ingress`, `kube-apiserver`,
  `host`/`remote-node`, `world`), not pods. Cilium unions the two.
- **Gateway traffic** reaches backends as the `ingress` entity (Hubble shows
  it as `reserved:ingress`) when Envoy runs on the pod's node, but as
  `remote-node` when Envoy is on another node, since the tunnel carries the
  source node's identity. Every Gateway-fronted app allows `ingress`,
  `remote-node` and `host` on its port; Authelia's forward-auth is also called
  by Envoy, so Authelia allows it too. Allowing only `ingress` (the first
  version, 2026-10-05) made Envoy's ext-auth call fail across nodes, and Envoy
  answers a failed ext-auth with a bare 403 on every gated host.
- **Calling the Gateway from inside the cluster** (e.g. Headlamp's OIDC discovery against `auth.jakerobb.org`) needs
  an egress rule for the Gateway *and* one for the backend pods behind it (Authelia on 9091). Cilium's Gateway Envoy
  enforces the client's egress policy against the backend it routes to, and answers a bare `403 Access denied` when
  that's missing; Hubble shows `http-request DROPPED` on `cilium-gateway-homelab-gateway`. Found 2026-10-08, when
  Headlamp login broke with "failed to get provider".
- **Kubelet probes** come from `host`, which Cilium always allows; nothing
  needs a rule for them.
- **LoadBalancer apps** (Unbound, NetworkOptimizer's speed test) allow
  `world` (the LAN) plus `remote-node` and `host`, since a LAN client may
  arrive SNAT'd through another node and Home Assistant arrives from its
  node's IP. ClusterIP-only apps that Home Assistant reaches (Mosquitto,
  Z-Wave JS UI's WebSocket, matter-server) allow just `remote-node` and `host`.
- **Egress** is by destination: DNS (kube-dns), the API server where a
  ServiceAccount is used, in-cluster peers by namespace and label, LAN hosts
  by `/32` and port, and "the internet" as `0.0.0.0/0` minus RFC1918 on 443
  (80 for SearXNG, 53 for cert-manager's DNS-01 checks). The RFC1918 exclusion
  is what keeps a compromised pod off the LAN and the cluster.
- **FQDN egress (ClickHouse).** SigNoz's ClickHouse `udf-init` init container downloads a binary from GitHub on every
  pod start, so a restart fails under default-deny (it did on 2026-10-08: ClickHouse sat in `Init:Error` for about six
  hours before anyone noticed). `signoz-clickhouse-init-egress` in
  [`signoz.yaml`](../manifests/network-policies/signoz.yaml) allows just `github.com` and GitHub's release-asset hosts on
  443 using `toFQDNs`. It only works with the `rules.dns` on the DNS rule beside it,
  which sends those pods' lookups through Cilium's DNS proxy. If the init container fails again, check where the
  download redirects now (`curl -sIL <url>`) and add that host.
- **FQDN egress (Zigbee2MQTT OTA).** Zigbee2MQTT downloads the [zigbee-OTA](https://github.com/Koenkk/zigbee-OTA) index and
  firmware images for Hue, Third Reality and innr devices (976 index entries as of 2026-10-19, all on
  `raw.githubusercontent.com` over HTTPS). Under default-deny every download failed with `fetch failed`, so HA's
  Zigbee "update" buttons did nothing (found 2026-10-19). `manifests/zigbee2mqtt/networkpolicy.yaml` now allows just that
  host on 443, with the same `rules.dns` proxy. If a vendor's firmware later comes from another host, add it there, or
  fall back to the usual "internet minus RFC1918 on 443" rule.
- **FQDN egress (Network Optimizer block lists).** Its public block lists stayed empty under default-deny: every hourly
  refresh timed out and logged `Public block list ... not refreshed, keeping 0 entries`, while the pod looked healthy.
  [`manifests/network-optimizer/networkpolicy.yaml`](../manifests/network-optimizer/networkpolicy.yaml) allows
  `www.spamhaus.org` and `api.cloudflare.com` on 443, with the same `rules.dns` proxy. Each list turned on later in the app
  needs its host added there, or it fails silently the same way.
- **Not covered.** `hostNetwork` pods ignore pod policy: Home Assistant,
  Matter Server, Scrypted, node-exporter, the CSI node pods, node-tuning and
  Cilium itself. `kube-system`, `argocd` (its chart ships its own policies) and
  `arc-runners` (its own, see the ARC section) are unchanged. The two
  CronJob backup pods in `homeassistant` and `scrypted` are unrestricted too,
  since those namespaces have no default-deny (their main pods are
  `hostNetwork`).
- **Prometheus** may reach anything in-cluster (it scrapes everything) plus its
  two static LAN targets (Telegraf on the MBP, the Proxmox node-exporter); if
  you add a static scrape target, add it to `prometheus-scrape` in
  [`monitoring.yaml`](../manifests/network-policies/monitoring.yaml).
- **Debugging.** A new or changed flow that stops working is a drop. On
  rpi5-1, `kubectl -n kube-system port-forward svc/hubble-relay 4245:80 &`,
  then `hubble observe -n <namespace> --verdict DROPPED --last 200`. The drop
  names the source, destination and port to add. Deleting the namespace's
  `default-deny` is the quick way to confirm a policy is the cause.
- **Port gotcha.** Policy sees the pod's port, after Service translation, not the Service port. The
  NetworkOptimizer speed test is Service port 3005 but pod port 3000, and the first version of its policy allowed
  3005. Check `kubectl get endpointslices` for the real port.
- **Known guesses.** NetworkOptimizer may use TCP to the internet for an update check or WAN test; today it gets only
  ICMP echo out (path analysis) and its block lists' hosts. If a feature stops working, find the host in Hubble's drops
  and add it. The democratic-csi controllers get TrueNAS on 80 and 443 only.
