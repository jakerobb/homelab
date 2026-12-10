# Alert on the NAS pool's health and capacity

[`truenas-exporter`](../../../manifests/truenas-exporter/deployment.yaml) has scraped the NAS's pool state into Prometheus
since it was deployed, but nothing alerts on it. No `PrometheusRule` in the repo or the cluster mentions a `truenas_`
metric (`kubectl get prometheusrules -A -o yaml | grep -ci truenas` prints `0`); the only consumer is Glance's NAS widget
([`../../../manifests/glance/glance.yml`](../../../manifests/glance/glance.yml)). So none of these would reach ntfy:

- **The pool degrades or faults** (`truenas_pool_healthy` 0, or `truenas_pool_status` other than `ONLINE`). The `data`
  pool is a single SSD with no redundancy (see
  [HexOS B2 backup bucket deletion](../future/hexos-b2-backup-bucket-deletion.md)), so the first sign of a failing disk
  matters, and every NFS and iSCSI volume in the cluster lives on it.
- **The pool fills up.** It is at about 47% today
  (`truenas_pool_used_bytes / (truenas_pool_used_bytes + truenas_pool_available_bytes)`). ZFS slows sharply past about
  80% and writes fail at 100%, which would take down every app with a volume there.
- **The exporter can't reach TrueNAS** (`truenas_up` 0), say because the API key was revoked or the certificate was
  regenerated (the pinned fingerprint then stops matching). The pod stays healthy, so the chart's `TargetDown` doesn't
  fire, and the two alerts above go quiet without anyone noticing.

## Fix

Add `manifests/truenas-exporter/prometheusrule.yaml`, in the style of
[`../../../manifests/nut-exporter/prometheusrule.yaml`](../../../manifests/nut-exporter/prometheusrule.yaml):

- `NASPoolUnhealthy`: `truenas_pool_healthy == 0 or truenas_pool_status{status!="ONLINE"}`, critical, a short `for`.
- `NASPoolFilling`: the used fraction above 0.8 for 30m, warning; optionally a critical one at 0.9.
- `NASExporterCantReachTrueNAS`: `truenas_up == 0` for 10m, warning, pointing at the pod's log (it names the error,
  including a fingerprint mismatch and the new fingerprint).

Keep annotation lines from starting with a `{{ template }}`, as the other rule files note, so Renovate can still parse
the file.

## Check

`kubectl -n truenas-exporter get prometheusrule` lists the rule, and the three alerts show as inactive under Prometheus's
Alerts page. Temporarily lowering the fill threshold below 0.47 in a test copy of the rule (or using `promtool test
rules`) shows `NASPoolFilling` firing and reaching ntfy.
