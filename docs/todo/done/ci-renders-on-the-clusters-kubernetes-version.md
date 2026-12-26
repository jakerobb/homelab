# CI renders on the cluster's Kubernetes version (2026-12-26)

**Done.** [`render-manifests.py`](../../../scripts/ci/render-manifests.py) passes `--kube-version` to every `helm template`, so
that charts gating on `.Capabilities.KubeVersion` render in CI as they would under ArgoCD. It still said 1.37.1, the version from
when the linter was added, after the cluster had gone to v1.37.2, v1.37.3 and v1.37.4. A patch version doesn't change what charts
render, but the same drift across a minor version (1.38) could have, and the PR's rendered diff would have hidden it.

- `KUBE_VERSION` is now 1.37.4, matching `kubectl version`'s server version.
- The [rolling-node-change skill](../../../.claude/skills/rolling-node-change/SKILL.md) lists it among the things to bump after
  `talosctl upgrade-k8s`.
- The [upgrade-checker skill](../../../.claude/skills/upgrade-checker/SKILL.md) compares it with the cluster every day, so a missed
  bump gets reported.

Renovate doesn't manage it on purpose: it would bump the value when a release comes out, before the cluster is upgraded.
