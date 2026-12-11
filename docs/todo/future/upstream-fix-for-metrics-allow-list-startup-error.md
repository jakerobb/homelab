# Upstream fix for "The manifest file is empty" startup error

**Waiting on:** review and merge of [kubernetes/kubernetes#144834](https://github.com/kubernetes/kubernetes/pull/144834)
(our PR, opened 2026-12-09; no separate issue). `kube-apiserver`, `kube-scheduler` and `kube-controller-manager` each log
`The manifest file is empty, ignoring.` at error level once per start, even with default flags. It's harmless: it only
means no metric label allow-list is configured. It's a regression in v1.36, from
[kubernetes/kubernetes#131572](https://github.com/kubernetes/kubernetes/pull/131572). Kubernetes was in code freeze for
v1.38 when the PR was opened, so expect it in v1.39 at the earliest. We decided not to ask for a cherry-pick.

**To check:** `gh pr view 144834 -R kubernetes/kubernetes --comments` (review comments, `/ok-to-test`, CI, labels).
Review feedback is Jake's to answer: amend the single commit in `~/dev/kubernetes` (branch
`metrics-quiet-unset-allowlist`) and `git push --force-with-lease`, no fixup commits. Once it merges, find the first
release that has it (the PR's milestone, or `git tag --contains <merge commit>`). When the cluster runs that Kubernetes
version, confirm none of the three logs the message
(`kubectl -n kube-system logs <pod> | grep -c "The manifest file is empty"` should be 0 for each), then remove its entry
from the known-noise list in
[`../../../.claude/skills/upgrade-checker/SKILL.md`](../../../.claude/skills/upgrade-checker/SKILL.md) and delete this item.
No target date; this depends on upstream.
