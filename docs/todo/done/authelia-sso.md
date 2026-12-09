# Authelia SSO

**Fronting ArgoCD only — done 2026-09-13.** Single-pod Authelia (SQLite + in-memory sessions, no Postgres/Redis) via
real OIDC against ArgoCD's native OIDC-client support; see
[`../../../argocd/README.md`](../../../argocd/README.md#authelia-sso-decided-2026-09-13). Also stood up `local-path-provisioner` as
the cluster's first `StorageClass`
— first PVC-backed workload under ArgoCD's `prune: true`, so its reclaim policy was deliberately set to `Retain`. It was
a deliberate bridge until real HexOS-backed storage landed (see "HexOS storage" below); `hexos-iscsi`
has since superseded it as the cluster's default `StorageClass`, and Authelia itself was migrated onto `hexos-iscsi`.
Remaining, not covered by this entry: adding an `access_control` rule (and per-app OIDC/forward-auth)
as each Compose workload actually migrates into the cluster — tracked as an open item.
