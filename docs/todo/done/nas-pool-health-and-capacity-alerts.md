# NAS pool health and capacity alerts (2026-12-10)

**Done.** [`truenas-exporter`](../../../manifests/truenas-exporter/deployment.yaml) had scraped the NAS's pool state into
Prometheus since it was deployed, but nothing alerted on it: its only consumers were Glance's NAS widget and SigNoz. That
mattered because the `data` pool is a single SSD with no redundancy (see
[HexOS B2 backup bucket deletion](../future/hexos-b2-backup-bucket-deletion.md)), and every NFS and iSCSI volume in the
cluster lives on it.

[`manifests/truenas-exporter/prometheusrule.yaml`](../../../manifests/truenas-exporter/prometheusrule.yaml) now sends
these to ntfy through Alertmanager:

- **`NASPoolUnhealthy`** (critical, 2m): `truenas_pool_healthy` is 0 *or* `truenas_pool_status` isn't `ONLINE`. Either
  on its own counts, because TrueNAS can call an `ONLINE` pool unhealthy (read, write or checksum errors). `or on` keeps
  it to one alert per pool, and the description names the ZFS status.
- **`NASPoolFilling`**: used / (used + available) on the pool's root dataset, the figure the TrueNAS UI shows. Warning
  over 80% for 30m (ZFS slows sharply past about 80%), critical over 90% for 15m. They share an alertname so the
  critical one inhibits the warning. This fraction reaches 100% exactly when writes fail, and runs slightly ahead of the
  raw allocation (46.6% against 45.1% at the time), so it's the conservative one to alert on.
- **`NASExporterCantReachTrueNAS`** (warning, 10m): `truenas_up` is 0. The exporter drops every pool series when it
  can't query TrueNAS, so without this the two alerts above would go quiet rather than fire. The description points at
  the pod's log, which names a fingerprint mismatch (with the new fingerprint) or an authentication error. The chart's
  `TargetDown` still covers the exporter pod itself.

Every expression aggregates by `(namespace, pool)`, so an exporter pod restart doesn't turn a firing alert into a new
one.

## How it was checked

- `promtool test rules` (3.16.0, the cluster's version) against the rule groups: the live values on 2026-12-10 (ONLINE,
  healthy, 46.6% used) fire nothing; DEGRADED-and-unhealthy fires one alert, not two; ONLINE-but-unhealthy fires; two
  overlapping exporter pods fire one alert; 85% fires the warning after 30m and no critical; 95% fires the critical
  after 15m and both after 30m; `truenas_up` 0 with no pool series fires after 10m, with the pool alerts silent.
- `kubectl apply --dry-run=server` passes the prometheus-operator admission webhook.
- The file still parses once Renovate strips its `{{ }}` templates (the `scripts/ci/check-renovate-parse.py` logic).

After merge: `kubectl -n truenas-exporter get prometheusrule` lists `truenas-exporter`, and the three alerts show as
inactive on Prometheus's Alerts page.
