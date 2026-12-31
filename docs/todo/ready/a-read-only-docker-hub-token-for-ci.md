# A read-only Docker Hub token for CI

**Priority:** medium

A loose end from the 2026-10-09 [shared CI and Renovate work on the four Go apps](../done/go-apps-shared-ci-required-checks-and-renovate-coverage.md).

CI's `docker` job logs in with the same `DOCKERHUB_TOKEN` that publishes images, and any branch in these repos can read
it during a CI run. Create a second, read-only (public repositories) token, store it as a separate secret, and use that
one in `ci.yml`. Leave the write token to `docker-publish.yml`.
