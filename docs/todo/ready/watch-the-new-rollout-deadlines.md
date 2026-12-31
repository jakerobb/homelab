# Watch the new rollout deadlines

**Priority:** low

The readiness probes, the cluster-wide 180s deadline policy and the tightened startup budgets are all live (see
[Readiness probes everywhere we can](../done/readiness-probes-and-a-cluster-wide-progress-deadline.md)). What's left is watching them on real rollouts:

- Watch for an unexpected `ArgoAppDegraded` on a slow rollout: the cluster default is 180s, and an app that legitimately needs
  longer wants an explicit value (startup budget + 2 minutes) or the annotation (see `docs/adding-an-app.md`).
- Home Assistant's recorder migration is checked: the 2026.11.0 upgrade stayed Ready with 0 restarts (2026-11-09), so its startup
  budget is enough. The same check is still open for InfluxDB after an unclean stop, which would replay its WAL, and for
  zigbee2mqtt if its coordinator handshake runs long.
- One slow rollout is unexplained: on 2026-11-04, `signoz-k8s-infra`'s `ArgoAppProgressingTooLong` fired from 15:13 to 17:18 UTC,
  with `KubeDaemonSetRolloutStuck` for its otel-agent over the same span. A DaemonSet stuck for two hours points at one node (the
  MBP or the Mac Studio worker?). Find which pod was stuck, via SigNoz logs for that window, and why.
- Still without a readiness probe, by choice or because the chart has no setting: see the "Not done" list in
  [`../../../argocd/README.md`](../../../argocd/README.md#readiness-probes-and-a-cluster-wide-progress-deadline-added-2026-10-18).
