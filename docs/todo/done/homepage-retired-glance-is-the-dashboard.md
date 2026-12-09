# Homepage retired; Glance is the dashboard

**Done (2026-10-10).** After more than a week of using Glance exclusively, Homepage was removed (Application,
`manifests/homepage/`, the widget-credential ExternalSecrets, its Authelia `ReferenceGrant` entry, and the
`gethomepage.dev/*` annotations on every other app's route) and Glance moved from `glance.jakerobb.org` to
`home.jakerobb.org`. The old Glance hostname and its Authelia rule are gone. Details:
[`../../../argocd/README.md`](../../../argocd/README.md#glance-deployed-2026-09-23-the-homelab-dashboard-since-2026-10-10).
