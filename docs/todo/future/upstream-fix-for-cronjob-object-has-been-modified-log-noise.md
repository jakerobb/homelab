# Upstream fix for CronJob "object has been modified" log noise

**Waiting on:** review and merge of [kubernetes/kubernetes#144785](https://github.com/kubernetes/kubernetes/pull/144785)
(our PR, opened 2026-12-08), which fixes [kubernetes/kubernetes#144783](https://github.com/kubernetes/kubernetes/issues/144783)
(our issue). `kube-controller-manager` logs `error syncing CronJobController <ns>/<name>, requeuing: Operation cannot be
fulfilled on cronjobs.batch ... the object has been modified` a few seconds after a fraction of CronJob runs, about 80 a
day for `eso-restarter` and one per run or so for the daily ones. It's harmless: after the controller deletes an old Job
for the history limit and writes the CronJob status, the requeue from that delete can read a CronJob from the informer
cache that doesn't have the write yet, so it sends the same status update again with a stale `resourceVersion` and gets a
conflict. The retry succeeds. The issue has the trace, a repro (6 of 30 runs on a one-minute CronJob) and latency
measurements. The PR logs a conflict at V(4) instead of through `HandleError`, with a unit test. Kubernetes was in code
freeze for v1.38 when it was opened, so expect it in v1.39 at the earliest. An earlier report of the same thing,
#121070, was closed by the stale bot without triage.

**To check:** `gh pr view 144785 -R kubernetes/kubernetes --comments` (review comments, `/ok-to-test`, CI, labels) and
`gh issue view 144783 -R kubernetes/kubernetes --comments`. Review feedback is Jake's to answer: amend the single commit
in `~/dev/kubernetes` (branch `cronjob-quiet-conflict`) and `git push --force-with-lease`, no fixup commits. If a
maintainer asks for option 2 or 3 from the issue instead, that's a rework of the PR, not a new one. Once it merges, find
the first release that has it (the PR's milestone, or `git tag --contains <merge commit>`). When the cluster runs that
Kubernetes version, confirm the controller-manager logs no longer show the conflict
(`kubectl -n kube-system logs <kube-controller-manager pod> --since=24h | grep -c "Operation cannot be fulfilled on cronjobs"`
should be 0), then remove the CronJob entry from the known-noise list in
[`../../../.claude/skills/upgrade-checker/SKILL.md`](../../../.claude/skills/upgrade-checker/SKILL.md) and delete this item. No target
date; this depends on upstream.
