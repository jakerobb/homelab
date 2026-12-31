# Replace SigNoz's ZooKeeper with ClickHouse Keeper

**Priority:** low

ClickHouse's replicated tables keep their coordination state in ZooKeeper (`signoz-zookeeper-0`: a JVM using ~440Mi,
on an 8Gi `hexos-iscsi` PVC). Since chart 1.0.0 the chart's default is ClickHouse Keeper, which ships with ClickHouse,
is lighter, and is what upstream now tests against. We kept ZooKeeper for the 1.0 upgrade on purpose
([`../../../argocd/README.md`](../../../argocd/README.md#upgrading-to-chart-100), "ZooKeeper is kept on purpose"), and the
values still say `keeper.enabled: false` / `zookeeper.enabled: true`.

Don't just flip those two values. ClickHouse would start on an empty coordination store and the replicated tables
would go read-only, the same failure as the 2026-11-21 log-ingestion stall (see [SigNoz log ingestion stalled twice](../done/signoz-log-ingestion-stalled-twice-now-alerted.md)), but on every
table. Follow the upgrade guide's "Migrate ZooKeeper to ClickHouse Keeper" procedure
([guide](https://signoz.io/docs/operate/migration/upgrade-0-152/)), which carries the existing state over. Rough
steps:

- **Snapshot first.** `ssh truenas-ops` and `sudo zfs snapshot <zvol>@pre-keeper` for the ClickHouse and ZooKeeper
  zvols (`zfs list -t volume | grep <pvc-id>`). Those snapshots are the rollback.
- **Migrate and switch** in a quiet window, per the guide. Then set `keeper.enabled: true` and
  `zookeeper.enabled: false` in [`../../../argocd/apps/signoz/application.yaml`](../../../argocd/apps/signoz/application.yaml),
  giving Keeper `persistence.storageClass: hexos-iscsi`, requests/limits, and the Radar annotation if it needs one.
- **Verify.** `kubectl -n signoz get chi` is `Completed`, and its `spec.configuration.zookeeper` points at Keeper.
  `system.replicas` has no `is_readonly = 1` rows. New logs arrive, and the "SigNoz logs stale" alert stays quiet.
- **Clean up.** Delete the old `data-signoz-zookeeper-0` PVC once Keeper has run for a while. Then update the
  ZooKeeper comments in `application.yaml` and the SigNoz section of `argocd/README.md` (the "ZooKeeper is kept on
  purpose" note and the resource table).
