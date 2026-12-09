# Metrics: instant metrics (metrics-server + kube-prometheus-stack)

**Done.** `metrics-server`
([`../../../argocd/README.md`](../../../argocd/README.md#metrics-server-decided-and-deployed-2026-09-17))
covers the Kubernetes Metrics API (`kubectl top`). Turns out that alone wasn't enough for OpenLens's own graphs/usage
bars — those are Prometheus- backed specifically, confirmed directly by OpenLens itself when it wasn't there yet — so
`kube-prometheus-stack`
([`../../../argocd/README.md`](../../../argocd/README.md#kube-prometheus-stack-decided-and-deployed-2026-09-17))
was added too (Grafana still off; Alertmanager was off initially but has since been enabled — see "Alerting" below).
Remote-writing to a proper timeseries database instead of relying on Prometheus's own short-lived (10-day) local storage
is still open, tracked separately.
