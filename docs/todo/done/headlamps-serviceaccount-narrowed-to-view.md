# Headlamp's ServiceAccount narrowed to `view`

**Done (2026-10-21), verified 2026-10-22.** The `headlamp` ClusterRoleBinding
([`../../../manifests/headlamp/clusterrolebinding.yaml`](../../../manifests/headlamp/clusterrolebinding.yaml)) now binds Headlamp's own
ServiceAccount to the built-in `view` role instead of `cluster-admin`, so a compromised Headlamp pod no longer owns the cluster.
Once logged in through OIDC, Headlamp sends the user's own token to kube-apiserver, and the `oidc-admin` binding authorizes it.
Verified by scaling the Browserless deployment from Headlamp: the write succeeded (ArgoCD's self-heal reverted it a second later),
and `kubectl auth can-i update deployments/scale` answers no for the ServiceAccount and yes for `jakerobb@gmail.com`. If a Headlamp
feature ever breaks, it's using the ServiceAccount's token; give it a small custom role rather than restoring `cluster-admin`.
