# Pin container images by digest

**Priority:** medium

From the [2026-10-04 security review](security-areas-the-2026-10-04-review-didnt-cover.md).

`docker:pinDigests` is in `renovate.json` (2026-11-09; see `argocd/README.md`, "Image digest pinning"), alongside the existing
GitHub Actions pinning. A local Renovate dry run found 50 images to pin. What's left:

- Review and merge the grouped "container image digest pins" PR when Renovate opens it, then watch ArgoCD sync every app (the
  image is the same, but each pod is replaced). Then move this item to [Done](../done/).
- Pin the `tag:` values in the Authelia and democratic-csi Helm values, which are deliberately excluded for now. Check with
  `helm template` that each chart renders `tag: vX@sha256:...` into a valid image reference, then widen those regex managers to
  capture `currentDigest` and drop the exclusion rule in `renovate.json`.
- Decide whether digest-only updates for any images should auto-merge (today they don't; a same-tag rebuild is a manual PR).
