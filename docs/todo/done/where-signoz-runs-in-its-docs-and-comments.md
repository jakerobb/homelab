# Where SigNoz runs, in its docs and comments (2026-12-26)

**Done.** [`argocd/apps/signoz/application.yaml`](../../../argocd/apps/signoz/application.yaml) and the SigNoz section of
[`argocd/README.md`](../../../argocd/README.md) said that SigNoz runs on `talos-worker-mbp`, on chart 0.142.1. Nothing pins it to a
node, and the chart has moved on. Both now say that it runs on whichever workers have room, with every stateful piece on
`hexos-iscsi`, and leave the version to `targetRevision`.

- The application's comments give the reason for each limit as it stands, not a history of earlier values. That's in git.
- The README's resource table had old numbers for ZooKeeper and the otel-collector, and now matches the application.
- The README's manual CRD step is gone. It only applied to charts before 1.0.0.

The dated measurements in the README are unchanged, including the ones taken on `talos-worker-mbp`.
