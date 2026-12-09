# Pin GitHub Actions to commit SHAs

**Done (2026-10-05).** All workflow actions are pinned to full-length commit SHAs (#165), and "Require actions to be
pinned to a full-length commit SHA" is on in Settings, Actions, General. `renovate.json` extends `helpers:pinGitHubActionDigests`, so Renovate pins any newly added tag and keeps the pins
current.
