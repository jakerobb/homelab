# Memory requests for SigNoz's ClickHouse operator

**Priority:** low

**Unblocked (2026-12-02):** since signoz chart 1.0.0 the operator comes from Altinity's `altinity-clickhouse-operator`
subchart, which has `operator.resources` and `metrics.resources`. Both containers of `signoz-clickhouse-operator` still
run with none (about 30Mi used together). Set requests under `altinity-clickhouse-operator` in
[`../../../argocd/apps/signoz/application.yaml`](../../../argocd/apps/signoz/application.yaml), from real usage.
