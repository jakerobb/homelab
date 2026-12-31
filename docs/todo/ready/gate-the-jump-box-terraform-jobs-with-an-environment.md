# Gate the jump-box Terraform jobs with an Environment

**Priority:** medium

From the [2026-10-04 security review](security-areas-the-2026-10-04-review-didnt-cover.md).

Deferred 2026-10-04. The Terraform plan and apply jobs run on rpi5-1, which holds Terraform's SOPS age key, for any PR
from a branch in this repo. Renovate's token now has the Workflows permission, so a stolen token could push a branch
that changes a workflow and runs on that runner. Putting those jobs behind a GitHub Environment with you as a required
reviewer closes that, at the cost of approving each Terraform PR (including Renovate's provider bumps) before it runs.
Revisit if the token's scope widens, a second person gets write access, or the jump box gains more access.
