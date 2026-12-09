# SigNoz dashboards as code, and a Temperatures dashboard

**Done (2026-09-27).** SigNoz dashboards are managed by Terraform in
[`../../../terraform/signoz/README.md`](../../../terraform/signoz/README.md), planned on PRs and applied on merge like the other stacks. It
authenticates with an API key for the `terraform` service account (Editor role). `/api/v2/dashboards` skips Authelia so
that key can get through; SigNoz checks the key itself, and the rest of SigNoz stays behind Authelia.

The first dashboard, **Temperatures**, has one panel per kind of sensor and one line per physical host: CPU, NVMe, GPU,
memory and other components, plus fan speed and Mac throttling. To get every host onto it:

- **MS-A2:** installed Debian's `prometheus-node-exporter` on the Proxmox host, scraped by Prometheus as job
  `node-exporter`, so the usual node alerts cover it too ([`../../proxmox-host-metrics.md`](../../proxmox-host-metrics.md)).
- **rpi5-1:** its Compose Telegraf also sends its temperatures and fan speed to SigNoz over OTLP.
- **Pi control planes:** node-exporter series now carry a `node` label with the node name.
- **MacBook Pro:** was already reporting.

Lessons:
- **Service-account roles:** a new SigNoz service account can end up with no role, even when one was picked during
  creation. `GET /api/v1/service_accounts/me` shows `serviceAccountRoles: null` when that happens, and every call is 403.
- **Panel queries:** SigNoz allows one query per panel. Several data sources on one panel go inside a single
  `signoz/CompositeQuery`.
- **First apply:** a new stack's first apply is manual, because the workflow refuses to apply against empty state.
