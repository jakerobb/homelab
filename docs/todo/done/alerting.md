# Alerting

**Done 2026-09-20.** `kube-prometheus-stack`'s Alertmanager is enabled, routed through the `ntfy-alertmanager` bridge to
`ntfy`'s `homelab-alerts`
topic — see
[`../../../argocd/README.md`](../../../argocd/README.md#kube-prometheus-stack-decided-and-deployed-2026-09-17). Only `severity` is
mapped to ntfy priority/tags today (
[`../../../manifests/ntfy-alertmanager/configmap.yaml`](../../../manifests/ntfy-alertmanager/configmap.yaml)).
