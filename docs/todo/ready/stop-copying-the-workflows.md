# Stop copying the workflows

**Priority:** medium

A loose end from the 2026-10-09 [shared CI and Renovate work on the four Go apps](../done/go-apps-shared-ci-required-checks-and-renovate-coverage.md).

`ci.yml` and `docker-publish.yml` are now copies in four repos, kept in sync by hand, and the last round showed how easily
they drift. A reusable workflow in one repo (called with the image name and whether there's a UI) would turn the
next change into one PR. The catch is that every repo then depends on one repo, and modbus's Swagger step is a special
case. Worth it if a fifth Go app turns up, or the next shared change is as big as this one was.
