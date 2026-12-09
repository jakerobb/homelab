# kubeconform external-secrets.io schema pin dropped (2026-11-12)

**Done.** The pin to catalog commit `f3e4382` is gone from [`../../../.github/workflows/lint.yml`](../../../.github/workflows/lint.yml). The
catalog's `main` loads the `ClusterSecretStore` schema again, even though datreeio/CRDs-catalog#991 and #964 were still open. A full
local render (218 files, 706 resources) validates with 0 errors, 17 files of which use `external-secrets.io`. The Cilium pin beside it
stays.
