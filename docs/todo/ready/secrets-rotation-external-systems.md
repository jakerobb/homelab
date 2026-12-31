# Secrets rotation (external systems)

**Priority:** medium

The goal is peace of mind and following best practice, not a compliance regime. Nothing has ever been rotated, and
there's no inventory. The scope is deliberately narrow: credentials issued by an *external* system (a provider's API
token, a service account), because those are the ones that grant access beyond this cluster and that a leak would
make worst. Out of scope: Authelia's internal keys and OIDC client secrets, the SOPS age key, the Talos secrets
bundle, and the Zigbee and Z-Wave network keys. Rotating those is invasive (re-pairing devices, re-encrypting the
Authelia database, re-keying every SOPS file) for little gain at this scale.

Rotating one of these is mostly small: create a new credential at the provider, put it in the `homelab-k8s` vault (or
re-encrypt the SOPS file), force-sync and restart the consumer (see "Adding or rotating a secret" in
[`../../../argocd/README.md`](../../../argocd/README.md#adding-or-rotating-a-secret)), confirm it works, then revoke the old one.
The old credential should be revoked last, so nothing breaks in between.

Rough inventory, to be checked against the repo, 1Password and each provider before trusting it:

- **Docker Hub:** the read-only token in the `renovate` GitHub Environment (`renovate-on-publish`).
- **Cloudflare:** the cluster's API token (cert-manager and external-dns, from the `homelab-k8s` vault) and Terraform's
  separate token (`terraform/cloudflare/secrets/`). Restock Radar's subscriber service adds three (2026-12): the
  `CLOUDFLARE_API_TOKEN` Actions secret in jakerobb/restock-radar that deploys its Worker, the Worker's `HOME_TOKEN`
  (also the home server's, which pulls from the Worker: `restock-radar-sync` in 1Password, so change both together),
  and its `TURNSTILE_SECRET` (the Terraform widget's; rotate it at Cloudflare, then put the new one). See
  restock-radar's `worker/README.md`. Its VAPID key (`restock-radar-vapid`) is the app's own, not a provider's, and
  isn't rotated: every subscribed device has its public key, so a new one strands them all.
- **TrueNAS:** API keys for democratic-csi (two drivers), and `truenas-exporter`. democratic-csi's key is
  already due for replacement with a least-privilege user; see [democratic-csi on TrueNAS's JSON-RPC API (hold HexOS/TrueNAS below 26.x)](../future/democratic-csi-on-truenas-json-rpc-api.md),
  and rotate it as part of that.
- **UniFi:** Unpoller's login, and `UNIFI_TOKEN` in the Compose `.env`.
- **Proxmox:** Terraform's token (`terraform/proxmox/secrets/`).
- **Home Assistant:** the `claude-ops-token` long-lived access token on the non-admin `claude` user (created 2026-10-19,
  stored in the `home-assistant-claude` item in the `homelab-k8s` vault). It can read every entity and call services, so
  treat it like an admin-adjacent credential; Claude only reads state with it.
- **GitHub:** the Renovate token, and the self-hosted runner's registration.
- **Backblaze B2:** the Terraform state key, the etcd-backup key, the P3 Plus backup key, and the NAS Cloud Sync key (the
  `b2-nas-backups` item in the `homelab-k8s` vault, scoped to `jakerobb-homelab-nas-backups`). All four should already be scoped to
  one bucket each; confirm that, and that none is the master key.
- **Brevo:** the SMTP login in `scripts/secrets/msmtprc.sops.yaml`.
- **1Password:** the `homelab-external-secrets` service account token, which can be replaced as documented under
  [ESO bootstrap](../../../argocd/README.md#eso-bootstrap-one-time-manual). It's the least risky one to practice on.
- **Not in the repo:** account logins (Cloudflare, B2, GitHub, UniFi, HexOS/TrueNAS admin, Hover). Passwords and 2FA are
  1Password's job; just check each account for long-lived API tokens nobody remembers creating.

Suggested approach:

1. The Compose migration is finished (only Unbound, Telegraf, Vector and `nut-upsd` remain), so the list is as short as it will get; check whether `UNIFI_TOKEN` and the NUT passwords are still needed.
2. Write a runbook under `docs/` (and add it to `docs-site/mkdocs.yml`'s `nav:`): for each credential, which provider
   issued it, its scopes, where it's stored, and how to rotate it. Note any that are over-privileged and replace them
   with narrower or per-consumer credentials as you go, which is the bigger win than the rotation itself.
3. Do one rotation of everything as a dry run, noting where it hurt.
4. Set an expiry wherever the provider allows one, and otherwise a yearly calendar reminder to rotate. Rotate
   immediately if a credential might have leaked (pasted somewhere, a laptop lost).
