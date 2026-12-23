# Cloudflare (Terraform)

Provider: [`cloudflare/cloudflare`](https://registry.terraform.io/providers/cloudflare/cloudflare/latest) — pinned version lives in `versions.tf`.

Manages the Cloudflare zones for the domains moved from Hover (2026-09). `jakerobb.org`
isn't in here: its records belong to external-dns and cert-manager (see
`argocd/README.md`), and it has its own zone-scoped token.

- `parked.tf` — domains held but unused: no web records, and a "sends no mail" record
  set so nobody can spoof mail from them.
- `restock-radar-dev.tf` — the public Restock Radar site: its R2 bucket on
  `restock-radar.dev` (and a preview bucket, detached), a Cache Rule, the page
  rewrite, security headers and CORS; and its subscriber service's D1 database,
  Turnstile widget and Worker route on `/api/*` (the Worker's code is deployed
  from the restock-radar repo). The zone was made by Cloudflare's
  registrar, so it's read with a data source, not managed. The deployment's side
  is in the restock-radar section of `argocd/README.md`.
- `jakerobb-dev.tf` — the `jakerobb.dev` zone and the records that aren't for the website or email.
- `jakerobb-dev-email.tf` — Email Routing for `jake@jakerobb.dev`.
- `jakerobb-dev-site.tf` — the personal website on R2: its buckets (site, photos, and the
  mini-apps its pages load), cache, header and redirect rules. See
  [Moving jakerobb.dev to R2](#moving-jakerobbdev-to-r2) for how it got there.

## Auth

Token **`homelab-terraform`**, created in the Cloudflare dashboard (My Profile → API
Tokens → Create Token → Custom token):

| Section | Setting |
|---|---|
| Permissions | Zone · Zone · Edit |
| | Zone · DNS · Edit |
| | Zone · Cache Rules · Edit |
| | Zone · Transform Rules · Edit |
| | Zone · Single Redirect · Edit |
| | Zone · Workers Routes · Edit |
| | Account · Workers R2 Storage · Edit |
| | Account · Workers Scripts · Edit |
| | Account · D1 · Edit |
| | Account · Turnstile · Edit |
| Account Resources | Include · Jakerobb@gmail.com's Account |
| Zone Resources | Include · All zones from an account · Jakerobb@gmail.com's Account |
| Client IP Address Filtering | Is in · rpi5-1's public IP (same one Brevo allowlists) |
| TTL | none |

"All zones from an account" rather than specific zones, because the token has to be
able to create new zones. The Cache Rules, Transform Rules, Workers and R2 rows are for
`restock-radar-dev.tf` (added 2026-12), and so are D1 and Turnstile (added 2026-12, for
the subscriber service). The IP filter means a leaked token is useless off the jump
box, which is the only place this runs; if the home IP changes, update it here and in
Brevo (`docs/email-alerts.md`).

Stored at `secrets/cloudflare-api-token.sops.yaml` — copy the `.example`, fill it in,
`sops -e -i` it. The B2 state key is shared with `terraform/proxmox` (same bucket,
different state key), so there's no second copy of it here.

## Running this

Same as `terraform/proxmox`: PRs touching `terraform/cloudflare/**` get a `plan` and
merges to `main` get an `apply`, via `.github/workflows/terraform-cloudflare.yml` on the
jump box's runner (see `docs/gha-terraform.md`). Manual runs use `./tf.sh` on the jump
box only.

**First apply is manual**, since the workflow refuses to apply against empty state (its
guard against a broken backend). On the jump box, after pulling the branch:

```bash
./terraform/cloudflare/tf.sh init
./terraform/cloudflare/tf.sh apply
```

## Moving jakerobb.dev to R2

This is done, and is kept as a record. Linode's DNS records have since been removed, so setting
either flag back to `false` now takes that hostname down instead of returning it to Linode.

Each step was its own PR or manual job, and the site stayed on Linode until step 6.

1. Merge `jakerobb-dev-site.tf` with both flags `false`. The apply creates three empty buckets and
   puts `apps.jakerobb.dev` on one of them.
2. In the Cloudflare dashboard (R2 → Manage API tokens), create two tokens, each with **Object Read
   & Write**: one limited to `jakerobb-dev-apps`, for the `car-calculators` and
   `network-designer` repos, and one limited to `jakerobb-dev-site`, for `jakerobb-dev`. In each repo,
   set the secrets `R2_ACCESS_KEY_ID` and `R2_SECRET_ACCESS_KEY`, and the variable `R2_ENDPOINT`
   (`./tf.sh output jakerobb_dev_r2_endpoint`).
3. In each app's repo, a push to `main` publishes its beta. Then run its **Promote to live** workflow, with the version
   left blank.
4. Copy the photos to `jakerobb-dev-media`, with the same paths, then set
   `jakerobb_dev_media_live = true`.
5. Add **Zone · Single Redirect · Edit** to the API token above. Run `jakerobb-dev`'s **Promote to live**
   workflow with the version shown in the corner of `beta.jakerobb.org`.
6. Set `jakerobb_dev_site_live = true`. This deletes Linode's records for `jakerobb.dev`, then puts
   the bucket there, so the site is down for the seconds in between, or until the apply is run
   again if Cloudflare hasn't caught up. Afterwards, check that mail to `jake@jakerobb.dev` still
   arrives: the bucket's record sits beside Email Routing's MX records.

A missing page gets R2's plain 404, not the site's own: R2 can't serve a page of ours for one.

## Moving a domain from Hover

Cloudflare's API can't start a registrar transfer, so the last step is by hand.

1. Add it here and apply. Cloudflare creates the zone and assigns two nameservers
   (`./tf.sh output name_servers`).
2. At Hover, set the domain's nameservers to those two. The zone goes Active in
   Cloudflare once it notices, usually within an hour.
3. At Hover, unlock the domain and get its auth code. WHOIS privacy can stay on.
4. In the Cloudflare dashboard, Domain Registration → Transfer Domains, select it,
   paste the auth code, pay (one year's renewal, added on top of the current expiry).
5. If Hover emails a transfer-out confirmation, approving it finishes the transfer
   sooner; otherwise it completes on its own in about 5 days.
