# jakerobb.dev — personal website, moved from Hover 2026-09-26. The site is on R2,
# which has its own records (jakerobb-dev-site.tf). These are what's left of the
# records copied from Hover's DNS; the ones for Linode, including the *.jakerobb.dev
# wildcard, went when everything there was retired.
# DNS-only (not proxied), same as it was at Hover.
locals {
  jakerobb_dev_records = {
    "acme-pg" = { name = "_acme-challenge.postgres.jakerobb.dev", type = "CNAME", content = "_acme-challenge.postgres.jakerobb.org" }
  }
}

resource "cloudflare_zone" "jakerobb_dev" {
  account = { id = var.cloudflare_account_id }
  name    = "jakerobb.dev"
  type    = "full"
}

resource "cloudflare_dns_record" "jakerobb_dev" {
  for_each = local.jakerobb_dev_records

  zone_id = cloudflare_zone.jakerobb_dev.id
  name    = each.value.name
  type    = each.value.type
  content = each.value.content
  proxied = false
  ttl     = 1 # automatic
}
