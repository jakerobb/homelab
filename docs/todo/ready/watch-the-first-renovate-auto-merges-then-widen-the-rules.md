# Watch the first Renovate auto-merges, then widen the rules

**Priority:** low

The tier-1 `AUTO-MERGE` rules in [`../../../renovate.json`](../../../renovate.json) (our own app images, GitHub Actions patch/digest, the
`renovate/renovate` image, patch bumps of Glance/Headlamp/Radar) are merged by the CronJob's 11:30am, 12:30pm and 1:30pm weekday runs
([`../../../manifests/renovate/cronjob.yaml`](../../../manifests/renovate/cronjob.yaml)).

Checked 2026-11-09: the schedule works. PRs 559 to 562 (our own images) were opened by the 11:30am run on Fri 2026-11-06 and merged at
12:31, 12:32, 1:31 and 1:32pm, two per run, and nothing has merged outside the window. The weekend ones (573, 574, 582) are
correctly still open. What's left:

- **Lint flakes block auto-merge.** PR 582 (and 577) failed `lint` on 2026-11-08 because `helm template` got `504 Gateway Time-out`
  from GitHub release downloads for six charts. A red `lint` means Renovate won't merge, and nothing retries. Re-run the job when it
  happens; better, make lint retry chart fetches (or cache them).
- Confirm the weekday of 2026-11-09 merged 573 and 574 (the first full weekday with a backlog), and that nothing fires
  `ArgoApp*` or `PodCantStart` after an own-image merge. No such alert fired in the 14 days to 2026-11-09.
- `internalChecksFilter: strict` isn't hiding updates that should be open (a package without a release timestamp and a
  `minimumReleaseAge` is held back; check the Dependency Dashboard).

Widening the rules themselves is mostly moot since 2026-12-25: the daily upgrade checker reviews and merges the rest (see
"Reviewed merges" in [`../../../argocd/README.md`](../../../argocd/README.md#renovate-dependency-updates-decided-and-deployed-2026-09-16)).
Still open from that list: the runner image and tool pins need a check that tests the new runner, not the old one.
