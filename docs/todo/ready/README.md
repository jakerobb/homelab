# Ready

Cluster-readiness backlog — each of these is its own effort, meant to be tackled separately rather than all at once.
This list is in roughly priority order.

- [Rehearse and schedule the Proxmox maintenance window](rehearse-and-schedule-the-proxmox-maintenance-window.md)
- [MacBook Pro host: finish the move to QEMU](macbook-pro-host-finish-the-move-to-qemu.md)
- [Repair or replace the ClickHouse volume](repair-or-replace-the-clickhouse-volume.md)
- [Back up the Matter server volume, then replace it](back-up-the-matter-server-volume-then-replace-it.md)
- [Restart Zigbee2MQTT when the coordinator's firmware changes](restart-zigbee2mqtt-when-the-coordinators-firmware-changes.md)
- [Let Network Optimizer fetch its block lists](let-network-optimizer-fetch-its-block-lists.md)
- [Keep the Pi 5 NIC mitigation on the Pis](keep-the-pi-5-nic-mitigation-on-the-pis.md)
- [Dual-stack cluster (IPv4 + IPv6)](dual-stack-cluster-ipv4-and-ipv6.md)
- [Secrets rotation (external systems)](secrets-rotation-external-systems.md)
- **Security hardening (from the 2026-10-04 review).** A read-only review of the repo, the cluster and rpi5-1 found a solid baseline (Authelia default-deny with two-factor, pinned image tags, key-only SSH, protected `main`) and the gaps below. Each is its own small effort. What the review did *not* cover (UniFi's inter-VLAN firewall and any WAN port forwards, what Cloudflare exposes to the internet, Proxmox and TrueNAS/HexOS API exposure, and 2FA on the GitHub, 1Password, Cloudflare and UniFi accounts) still needs a separate look.
  - [Narrow the rpi5-1 firewall's NUT rule](narrow-the-rpi5-1-firewalls-nut-rule.md)
  - [Pin container images by digest](pin-container-images-by-digest.md)
  - [Gate the jump-box Terraform jobs with an Environment](gate-the-jump-box-terraform-jobs-with-an-environment.md)
- **Go apps: loose ends from the 2026-10-09 CI and Renovate work.** The four Go apps (`restock-radar`, `nut-relay`, `truenas-exporter`, `modbus-eth-controller`) now share the same `ci.yml` and `docker-publish.yml`, have required PR checks and signed commits, and are covered by this repo's Renovate CronJob (see [Go apps: shared CI, required checks and Renovate coverage](../done/go-apps-shared-ci-required-checks-and-renovate-coverage.md)). Each item below is small and independent.
  - [Prove modbus's signed Swagger commit](prove-modbuss-signed-swagger-commit.md)
  - [Make the four repos' rulesets agree](make-the-four-repos-rulesets-agree.md)
  - [A read-only Docker Hub token for CI](a-read-only-docker-hub-token-for-ci.md)
  - [Let Renovate read vulnerability alerts](let-renovate-read-vulnerability-alerts.md)
  - [Stop copying the workflows](stop-copying-the-workflows.md)
  - [Smoke-test restock-radar in a temporary namespace](smoke-test-restock-radar-in-a-temporary-namespace.md)
- [VolumeSnapshots for the iSCSI volumes](volumesnapshots-for-the-iscsi-volumes.md)
- [Move the remaining hand-applied CRDs under ArgoCD](move-the-remaining-hand-applied-crds-under-argocd.md)
- [Watch the first Renovate auto-merges, then widen the rules](watch-the-first-renovate-auto-merges-then-widen-the-rules.md)
- [Watch the new rollout deadlines](watch-the-new-rollout-deadlines.md)
- [Resilience follow-ups from the 2026-10-18 audit](resilience-follow-ups-from-the-2026-10-18-audit.md)
- [ArgoCD automated sync for its own chart](argocd-automated-sync-for-its-own-chart.md)
- [Memory requests for SigNoz's ClickHouse operator](memory-requests-for-signozs-clickhouse-operator.md)
- [Replace SigNoz's ZooKeeper with ClickHouse Keeper](replace-signozs-zookeeper-with-clickhouse-keeper.md)
- [Decide whether to fork go-sdk and the 1Password SDK](decide-whether-to-fork-go-sdk-and-the-1password-sdk.md)
