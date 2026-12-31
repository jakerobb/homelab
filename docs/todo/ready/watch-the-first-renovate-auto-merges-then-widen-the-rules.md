# Watch the first Renovate auto-merges, then widen the rules

**Priority:** low

Since 2026-12-31 only our own images (`docker.io/jakerobb/*`) merge themselves; the daily upgrade checker reviews and merges the
rest (see "Reviewed merges" in [`../../../argocd/README.md`](../../../argocd/README.md#renovate-dependency-updates-decided-and-deployed-2026-09-16)).
The CronJob's 11:30am, 12:30pm and 1:30pm weekday runs do it, two per run
([`../../../manifests/renovate/cronjob.yaml`](../../../manifests/renovate/cronjob.yaml)). Checked 2026-11-09: the schedule works. What's left:

- **Lint flakes block auto-merge.** PR 582 (and 577) failed `lint` on 2026-11-08 because `helm template` got `504 Gateway Time-out`
  from GitHub release downloads for six charts. A red `lint` means Renovate won't merge, and nothing retries. Re-run the job when it
  happens; better, make lint retry chart fetches (or cache them).
- The runner image and tool pins need a check that tests the new runner, not the old one.
