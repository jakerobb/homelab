# Gateway API forward-auth (Cilium ExternalAuth filter)

**Done — wired up 2026-09-15, confirmed working live.** Cilium added a native, Gateway-API-standard way to delegate
auth to an external service (`ExternalAuth` HTTPRoute filter, GEP-1494) using the same `ext_authz` protocol Authelia
already speaks — shipped in **Cilium 1.20.0**; see
[`../../../talos/README.md`](../../../talos/README.md#cilium-version-management) for how the cluster's Cilium version is tracked
and upgraded. Needed for any Compose workload that
doesn't have its own OIDC support (most of them — NetworkOptimizer, change-detection, VictoriaLogs, etc.), since
Authelia's OIDC provider only directly helps apps that speak OIDC themselves (like ArgoCD/Grafana).

The dashboard app (`argocd/apps/homepage/`) was the pilot: its `HTTPRoute` carries an `ExternalAuth` filter
pointing at Authelia's `/api/authz/ext-authz/` endpoint (field shape verified live against this cluster's CRDs, see the
comment in `homepage/httproute.yaml`), plus the `access_control` rule and `ReferenceGrant` it needs
(`argocd/apps/authelia/application.yaml` and `referencegrant.yaml`). Confirmed working end-to-end post-sync (external
curl against `home.jakerobb.org`), and has been running well for days since. Authelia's `ext-authz` authz endpoint
works with zero explicit `server.endpoints.authz` config, as assumed going in. Second use added 2026-09-18 for
`argocd/apps/searxng/` (same filter/`access_control`/`ReferenceGrant` pattern), also confirmed live. Add the same
filter to each other protected app's `HTTPRoute` as it migrates.
