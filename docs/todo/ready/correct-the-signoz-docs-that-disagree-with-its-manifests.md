# Correct the SigNoz docs that disagree with its manifests

The SigNoz section of [`argocd/README.md`](../../../argocd/README.md) and a Terraform comment still describe SigNoz as it
was set up, not as it runs now. The one that matters most is about which of SigNoz's paths skip Authelia.

- **Which API paths skip Authelia.** `argocd/README.md` (around line 1757, "One exception (2026-09-27)") says
  `/api/v2/dashboards` skips Authelia and "Only that path is open". The same claim is in
  [`terraform/signoz/providers.tf`](../../../terraform/signoz/providers.tf), lines 4-7: "except /api/v2/dashboards".
  [`argocd/apps/signoz/httproute.yaml`](../../../argocd/apps/signoz/httproute.yaml) opens three:
  `/api/v2/dashboards`, `/api/v2/rules` and `/api/v2/notification_channels`. The route's own comment,
  [`terraform/signoz/README.md`](../../../terraform/signoz/README.md) and
  [`alert-packet-loss.tf`](../../../terraform/signoz/alert-packet-loss.tf) already say three. Someone reading the
  README to check what bypasses 2FA gets the wrong answer.
- **The federation selectors.** The README's `match[]` block (around line 1611) lists five selectors.
  [`argocd/apps/signoz/application.yaml`](../../../argocd/apps/signoz/application.yaml) now federates thirteen:
  the README is missing `kube-etcd`, `unpoller`, `nut-exporter`, `restock-radar`, `external-dns`, the `blackbox-*` jobs,
  `truenas-exporter` and `cert-manager/cert-manager`.
- **The k8s-infra chart version.** The README (around line 1645) says `signoz/k8s-infra` is at 0.17.1.
  [`argocd/apps/signoz-k8s-infra/application.yaml`](../../../argocd/apps/signoz-k8s-infra/application.yaml) is at
  0.18.0.
- **rpi5-1's logs.** The heading "Done (2026-09-22): rpi5-1's own Compose-host logs, dual-shipped" (around line 1684)
  and the paragraph under it describe Vector sending to VictoriaLogs and SigNoz, with "(Since 2026-10-01 SigNoz is the
  only destination; VictoriaLogs was retired.)" tacked on. Vector sends only to SigNoz.
- **Headlamp's Prometheus plugin.** "Headlamp's Prometheus plugin: confirmed viable, not yet switched over" (around
  line 1893) says the plugin isn't wired up yet, and should point at SigNoz "once exposure is live". The plugin is on:
  [`manifests/headlamp/deployment.yaml`](../../../manifests/headlamp/deployment.yaml) sets
  `HEADLAMP_STATIC_PLUGINS_DIR`, and it finds kube-prometheus-stack's Prometheus by the `headlamp-prometheus` Service
  label set in [`argocd/apps/kube-prometheus-stack/application.yaml`](../../../argocd/apps/kube-prometheus-stack/application.yaml).
  SigNoz has been exposed since September.
- **"Used to" comments.** `application.yaml` says the operator values "(it was clickhouse.clickhouseOperator)" (line
  168), and that the UniFi and UPS metrics "used to live in InfluxDB long-term" (lines 305 and 309). Git has that
  history. The comments only need to say why the jobs are federated: Prometheus keeps 10 days, and SigNoz keeps the
  history.

## Fix

- Make the README's "One exception" paragraph and `providers.tf`'s comment name all three paths. Better still, have
  them point at `httproute.yaml`'s comment, which already explains why each path is safe to open, instead of keeping
  their own lists.
- Replace the README's copy of the `match[]` list with a pointer to `application.yaml`. Keep the explanation of why
  kubelet and the API server are left out.
- Drop the k8s-infra version from the README, the way the main chart's was dropped.
- Retitle the rpi5-1 logs part to say what Vector does now, and drop the VictoriaLogs trial text.
- Rewrite the Headlamp section to say what Headlamp uses today. If pointing the plugin at SigNoz is still wanted, make
  that its own todo item rather than leaving a pending plan in the README.
- Reword the three comments to say how things are now.

Leave the dated measurements and incident notes alone. The README keeps those on purpose.

## Check

- Every path list for SigNoz in `argocd/README.md` and `terraform/signoz/` matches `httproute.yaml`, or points at it.
- `grep -n "0.17.1\|dual-shipped\|once exposure is live" argocd/README.md` prints nothing.
- `grep -n "it was\|used to" argocd/apps/signoz/application.yaml` prints only what's left on purpose (the OOM note
  is the reason for a limit, not history).
