# ArgoCD automated sync for its own chart

**Priority:** low

**Unblocked (2026-12-02):** the wait was for a few ArgoCD upgrades going cleanly through the manual sync (adopted
2026-10-18; see "Upgrading ArgoCD itself" in [`../../../argocd/README.md`](../../../argocd/README.md#upgrading-argocd-itself)). Many
argo-cd chart bumps have merged since (10.11.x to 10.20.2), and Argo is Synced and Healthy on v3.6.3; confirm that none
of those syncs went badly. Then consider `syncPolicy.automated` on
[`../../../argocd/apps/argocd/application.yaml`](../../../argocd/apps/argocd/application.yaml) so a merged Renovate bump is the whole
deploy. The case for it is a smaller blast radius than Cilium's (a broken Argo stops deploys, it doesn't take the network
down); the case against is that auto-sync keeps re-applying a bad version to a controller that can't revert it. Cilium
stays manual either way. **Mostly moot since 2026-12-26:** the daily upgrade checker syncs merged chart bumps itself and rolls back a bad one (see
"Reviewed merges" in the README), which auto-sync couldn't. Close this once that has gone well a few times.

Also rehearse the `helm install` recovery path first (noted in the README as untested since
adoption).
