# Renovate under the `all-branches` ruleset

**Done (2026-10-07).** The `all-branches` ruleset (matches every branch, requires signed commits) went Active on
2026-10-06. The 04:17 Renovate run on 2026-10-07 then pushed branches for PRs #192-#196 with no push rejection, and each
head commit verifies (`verified=true`; Renovate signs with its own SSH key, see the Renovate section of
[`../../../argocd/README.md`](../../../argocd/README.md)). No ruleset exclusion for `refs/heads/renovate/**` is needed.
