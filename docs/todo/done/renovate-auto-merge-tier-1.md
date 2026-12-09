# Renovate auto-merge, tier 1

**Done (2026-10-18).** A narrow slice of Renovate's PRs now merges itself once `lint` passes; everything else stays manual.
The rules are the `AUTO-MERGE` entries in [`../../../renovate.json`](../../../renovate.json): our own app images
(`docker.io/jakerobb/*`), GitHub Actions patch and digest bumps (held 3 days), the `renovate/renovate` image's minor and
patch (held 3 days), and patch bumps of Glance, Headlamp and Radar. Helm charts, CRD-bearing apps, Cilium, ArgoCD, ntfy, the
runner image and tool pins, Terraform and every major are excluded on purpose (reasons in
[`../../../argocd/README.md`](../../../argocd/README.md#renovate-dependency-updates-decided-and-deployed-2026-09-16)). Native GitHub
auto-merge can't follow a schedule, so Renovate merges itself (`platformAutomerge: false`) inside an `automergeSchedule` of
after 11am and before 1pm on weekdays, and the CronJob runs twice a day (4:30am opens PRs, 11:30am merges them) so a bad
deploy happens on a weekday at midday, with the owner at their desk and the house quiet. It was built after the safety net it relies on: the image-architecture and rendered-diff checks in `lint`,
the deploy alerts, and ArgoCD notifications to ntfy. Widening it is tracked in [Watch the first Renovate auto-merges, then widen the rules](../ready/watch-the-first-renovate-auto-merges-then-widen-the-rules.md).
