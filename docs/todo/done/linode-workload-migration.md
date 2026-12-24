# Linode workload migration

**Done (2026-12-23).** Nothing runs on Linode any more: the Kubernetes cluster (LKE), the other instances, the volumes and
Object Storage are all gone. It had been costing about $90/month.

- **jakerobb.dev** and its photos are served from Cloudflare R2, not from a small Linode instance as first planned. See
  [`../../../terraform/cloudflare/README.md`](../../../terraform/cloudflare/README.md#moving-jakerobbdev-to-r2).
- **The karting site** is retired, not moved. Its source and a database dump are kept in case I bring it back. The dump's
  checksum was verified, but it has never been test-restored, and the original volume is gone.
- **DNS:** the records pointing at Linode were removed from
  [`jakerobb-dev.tf`](../../../terraform/cloudflare/jakerobb-dev.tf), so nobody given one of those addresses later can serve
  content under `jakerobb.dev`.
