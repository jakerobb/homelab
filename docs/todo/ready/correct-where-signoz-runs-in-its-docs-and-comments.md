# Correct where SigNoz runs in its docs and comments

SigNoz's two descriptions of itself say it runs on `talos-worker-mbp`, on chart 0.142.1:

- [`argocd/apps/signoz/application.yaml`](../../../argocd/apps/signoz/application.yaml#L1-L10): "Runs on
  talos-worker-mbp ... a deliberately temporary/disposable node", and "Chart: verified live against charts.signoz.io
  (0.142.1, the current stable as of 2026-09-22)".
- [`argocd/README.md`](../../../argocd/README.md)'s SigNoz section, which opens with the same two claims (and pulls
  0.142.1 in its first `helm pull` command).

Neither is true now. The chart is 1.1.3 ([line 44](../../../argocd/apps/signoz/application.yaml#L44)), and nothing pins
SigNoz to a node: there's no `nodeSelector` or affinity in the app or in
[`signoz-nulls.yaml`](../../../argocd/helm-values/signoz-nulls.yaml). Live, ClickHouse (`chi-signoz-clickhouse-cluster-0-0-0`)
and the SigNoz app (`signoz-0`) are on `talos-worker-studio`, while ZooKeeper, the operator and the k8s-infra
collector are on `talos-worker-mbp`. The reason those sentences give for keeping everything on `hexos-iscsi`, so a pod
can move to another node without a data migration, still holds; it just applies to every node.

The application's comments also read as a change log in several places: "Limit raised 6Gi -> 8Gi 2026-10-22",
"Raised again 8Gi -> 12Gi 2026-11-08", "Memory raised 2026-09-24", "Raised again 2026-10-09 (2Gi -> 3Gi)", "CPU limit
raised 1 -> 2 on 2026-10-25", "TTL cut from 30 to 14 days 2026-11-08". The measurements behind each setting are worth
keeping; the sequence of earlier values is in git.

## Fix

In both places, say SigNoz runs on whichever workers have room, with every stateful piece on `hexos-iscsi`, and drop
the pinned chart version from the prose (`targetRevision` is the source of truth; keep the advice to check a new
version's values shape before bumping). In the application's comments, give each limit's reason as it stands (the
peak it covers, the failure it prevents) without the dates and earlier values. Leave the README section's measurement
tables alone: those are dated records on purpose.

## Check

`grep -n "talos-worker-mbp\|0.142.1" argocd/apps/signoz/application.yaml` finds nothing, the README's SigNoz section
no longer says it runs on one node, and `grep -nE "[Rr]aised.*20[0-9]{2}-" argocd/apps/signoz/application.yaml` finds
nothing.
