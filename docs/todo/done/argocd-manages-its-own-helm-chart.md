# ArgoCD manages its own Helm chart

**Done (2026-10-18).** ArgoCD's chart was the one recurring hand-run `helm upgrade`, so a merged Renovate bump only edited a
README code block and nothing deployed it. It's now an Application,
[`../../../argocd/apps/argocd/application.yaml`](../../../argocd/apps/argocd/application.yaml), reading
[`../../../argocd/install/values.yaml`](../../../argocd/install/values.yaml) through a `$values` ref, with **manual sync** like
Cilium (a bad version can break the controller that applies it). Before the first sync, `argocd app diff` and a server-side
diff of the rendered chart against the live resources showed only Argo's tracking annotation on each resource plus
`Prune=false` on the three CRDs (the chart already sets `ServerSideApply` on them; the `applicationsets` CRD is ~377KB), so no
`ignoreDifferences` was needed. The sync restarted nothing and the app stayed Synced on a hard refresh; the ten stale
`sh.helm.release.v1.argocd.*` Secrets were then deleted (never `helm uninstall`). Renovate now tracks `targetRevision` through
its built-in Argo manager, and the custom manager that watched the README was removed. Same day, the `argocd` CLI (v3.5.5, to
match the server) was installed on rpi5-1. Details: [`../../../argocd/README.md`](../../../argocd/README.md#upgrading-argocd-itself).
Automated sync is parked in [Future](../future/README.md).
