# CI: render and validate Kubernetes manifests

**Done (2026-09-24).** The `Kubernetes manifests` job in [`../../../.github/workflows/lint.yml`](../../../.github/workflows/lint.yml)
runs [`../../../scripts/ci/render-manifests.py`](../../../scripts/ci/render-manifests.py) to render everything ArgoCD would apply,
then validates the output with `kubeconform` against Kubernetes and CRD schemas (Gateway API, cert-manager, Cilium, and
so on). The script runs `helm template` on each Helm-based Application under `argocd/apps/` with its own
chart/version/values, and includes the raw YAML under `manifests/` as well. The payoff is that a breaking Renovate chart
bump now fails on its PR instead of showing up after merge as an unhealthy ArgoCD app. The job passed on the PR that
added it ([#17](https://github.com/jakerobb/homelab/pull/17)) and on the merge to `main`. It runs on a GitHub-hosted
runner and needs no secrets.
