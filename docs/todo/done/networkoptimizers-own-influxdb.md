# NetworkOptimizer's own InfluxDB

**Done (2026-09-29).** NetworkOptimizer's Flux queries had grown the shared Compose InfluxDB to 12.9G RSS earlier that
day, starving rpi5-1 and taking LAN DNS down with it. The app now has its own InfluxDB 2.9.1 in its namespace
([`../../../manifests/network-optimizer/`](../../../manifests/network-optimizer/)), with memory caps and a 30Gi `hexos-iscsi` PVC.
All of its history came across: a `--full` backup and restore (bucket IDs, org, `admin` and the app's token unchanged,
so only the app's InfluxDB URL changed), then the points written between the backup and the URL switch, copied as line
protocol. Record counts matched the source. `influxdb.jakerobb.org` moved to it. Renovate holds it below 3.0 because the
app needs Flux ([InfluxDB 2.x pin → 3.x](../future/influxdb-2-to-3.md)). Prometheus instead was evaluated and rejected: the app's
76 Flux queries would be a multi-week upstream rewrite. Details:
[`../../../argocd/README.md`](../../../argocd/README.md#its-own-influxdb-added-2026-09-29).

**Done (2026-10-01).** Moved both containers off `2.9.0-preview7` to the stable 2.9.0 release (shipped 2026-09-29). The
preview had been pinned since 2026-09-24 to test a feature the developer asked for, and Renovate couldn't move it
because it treats `-previewN` as a variant suffix. Renovate tracks the tags normally from here.
