# Prove modbus's signed Swagger commit

**Priority:** medium

A loose end from the 2026-10-09 [shared CI and Renovate work on the four Go apps](../done/go-apps-shared-ci-required-checks-and-renovate-coverage.md).

The publish workflow regenerates Swagger docs and commits them back to `main` with the `jakerobb-apps-bot` GitHub App's
token, through the GraphQL `createCommitOnBranch` call, so GitHub signs it. The app bypasses `main pr` and not
`main integrity`. Every publish so far found no docs changes, so that path has never actually pushed. Next time a PR
changes the API annotations, check the publish run after merge: "Commit and push changes" should succeed, and a new
`chore: auto-update swagger docs` commit should appear on `main` as verified, authored by the app. If it's rejected, the
error names the rule that blocked it.
