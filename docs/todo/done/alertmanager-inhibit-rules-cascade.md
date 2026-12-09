# Alertmanager inhibit_rules cascade

**Done (2026-09-24). It turned out to be live all along.** The todo item assumed the repo had no `inhibit_rules`, but
the live Alertmanager config already had all four of the chart's default rules. `alertmanager.config` in
`kube-prometheus-stack`'s values is a map that Helm deep-merges, and this repo's `config:` never set `inhibit_rules`,
so the chart's defaults stayed in effect. The rules are now written out explicitly in
[`../../../argocd/apps/kube-prometheus-stack/application.yaml`](../../../argocd/apps/kube-prometheus-stack/application.yaml),
identical to the defaults (confirmed by rendering the chart), so a future chart bump can't change them without showing up
in a diff. The comment there explains what each rule does. The main difference from the version sketched in the old todo
item: the critical→warning and warning→info rules match on `alertname` as well as `namespace`, so an unrelated critical
alert doesn't hide a different warning. Info alerts only notify when a warning or critical alert is firing in the same
namespace, which is how the `InfoInhibitor` rule is designed to work.
