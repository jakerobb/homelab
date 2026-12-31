# Make the four repos' rulesets agree

**Priority:** medium

A loose end from the 2026-10-09 [shared CI and Renovate work on the four Go apps](../done/go-apps-shared-ci-required-checks-and-renovate-coverage.md).

They drifted while being set up. restock-radar, nut-relay and truenas-exporter each have one `main` ruleset (deletion,
force-push, signatures, PR and checks, no bypass). modbus has two: `main integrity` (no bypass) and `main pr` (the app
can bypass). "Require branches to be up to date" is on for nut-relay and truenas-exporter and off for restock-radar and
modbus. restock-radar also requires `ui`, which the others don't have. Pick the settings you want, apply them everywhere
and write them down. Only modbus needs the split form, because it's the only one with a bot that pushes to `main`.
