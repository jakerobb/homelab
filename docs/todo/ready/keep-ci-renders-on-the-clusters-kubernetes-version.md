# Keep CI renders on the cluster's Kubernetes version

[`render-manifests.py`](../../../scripts/ci/render-manifests.py#L47-L49) passes `--kube-version` to every
`helm template` so that charts gating on `.Capabilities.KubeVersion` render "the same templates they would under
ArgoCD". Its comment says the value is "What the cluster runs", but the default is `1.37.1`, and nothing sets
`KUBE_VERSION` in [`lint.yml`](../../../.github/workflows/lint.yml#L77). The cluster runs v1.37.4
([`talos/README.md`](../../../talos/README.md), and `kubectl version` agrees).

The line hasn't changed since the linter was added on 2026-09-24. The upgrades to v1.37.2, v1.37.3 and v1.37.4
updated `talos/README.md` and the jump box's machine configs, but not this. The upgrade checklist in the
[rolling-node-change skill](../../../.claude/skills/rolling-node-change/SKILL.md) doesn't list it, so it will
keep drifting. A patch version doesn't change what charts render, but the first minor upgrade (1.38) can: a chart that
gates a template or an API version on the minor would then render one thing in CI and another in the cluster, and the
PR's render diff would hide the difference.

## Fix

Set `KUBE_VERSION` to `1.37.4`, and add `scripts/ci/render-manifests.py` to the "Kubernetes version (whole cluster)"
paragraph of the rolling-node-change skill, next to the machine configs bumped after `talosctl upgrade-k8s`. Don't hand
it to Renovate: it would bump the value when a release comes out, before the cluster is upgraded.

Optionally, have the upgrade-checker skill compare the value with `kubectl version`'s server version and report a
mismatch, so a missed bump shows up within a day.

## Check

`grep KUBE_VERSION scripts/ci/render-manifests.py` matches `kubectl version`'s server version, and the
rolling-node-change skill lists the file among the things to bump after a Kubernetes upgrade.
