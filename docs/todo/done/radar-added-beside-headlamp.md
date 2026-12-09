# Radar added beside Headlamp

**Done (2026-10-10).** [Radar](https://radarhq.io) runs at `radar.jakerobb.org` from its official Helm chart, with native
OIDC against Authelia. It impersonates the logged-in user, so Kubernetes RBAC (the existing `oidc-admin` binding) decides
what you can do, unlike Headlamp's shared cluster-admin ServiceAccount. Exec, port-forward and Helm writes are off.
Details, including the privileged-ServiceAccount trade-off and the secrets steps:
[`../../../argocd/README.md`](../../../argocd/README.md#radar-deployed-2026-10-10).
