# Unpoller (Compose workload migration)

**Done (2026-09-28).** The first service moved under the plan in [Ready](../ready/README.md) (ntfy went earlier, on its own).
Unpoller now runs in the cluster and exports Prometheus metrics instead of writing to InfluxDB's `unifi` bucket.
SigNoz federates `{job="unpoller"}` for long-term history. It's stateless and has no UI, so there's no PVC and no
Authelia rule. The InfluxDB history was not migrated. Details:
[`../../../argocd/README.md`](../../../argocd/README.md#unpoller-migrated-from-docker-compose-2026-09-28).

Its Grafana dashboards moved to SigNoz as Terraform-managed PromQL dashboards
([`../../../terraform/signoz/unifi-dashboards.tf`](../../../terraform/signoz/unifi-dashboards.tf)): unpoller's six stock ones and
the PoE/PDU half of the old Power dashboard, plus the UPS Tower. The Power dashboard's NUT UPS rows followed on
2026-09-29 (see nut-exporter below).
