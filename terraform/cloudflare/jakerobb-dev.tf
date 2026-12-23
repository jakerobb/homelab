# jakerobb.dev — personal website, moved from Hover 2026-09-26. The site is on R2,
# which has its own records (jakerobb-dev-site.tf). These are what's left of the
# records copied from Hover's DNS; the ones for the Linode Kubernetes cluster (LKE),
# including the *.jakerobb.dev wildcard, went when it was retired.
# DNS-only (not proxied), same as it was at Hover.
locals {
  jakerobb_dev_records = {
    "ci-a"     = { name = "ci.jakerobb.dev", type = "A", content = "162.216.16.151" }
    "ci-aaaa"  = { name = "ci.jakerobb.dev", type = "AAAA", content = "2600:3c03::f03c:92ff:fe98:28f9" }
    "job-a"    = { name = "job.jakerobb.dev", type = "A", content = "162.216.16.151" }
    "job-aaaa" = { name = "job.jakerobb.dev", type = "AAAA", content = "2600:3c03::f03c:92ff:fe98:28f9" }
    "db-a"     = { name = "db.jakerobb.dev", type = "A", content = "172.233.211.22" }
    "db-aaaa"  = { name = "db.jakerobb.dev", type = "AAAA", content = "2600:3c06::f03c:92ff:fe98:7e2" }
    "acme-pg"  = { name = "_acme-challenge.postgres.jakerobb.dev", type = "CNAME", content = "_acme-challenge.postgres.jakerobb.org" }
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
