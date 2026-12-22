# jakerobb.dev, the personal website, on Cloudflare R2: static files, published
# by GitHub Actions. It replaces the copy on Linode, whose DNS records are in
# jakerobb-dev.tf. The site's source is github.com/jakerobb/jakerobb-dev, and its
# beta runs in the cluster (manifests/jakerobb-dev-beta/).
#
# Three buckets, each on its own hostname:
#   - jakerobb-dev-apps, on apps.jakerobb.dev: the car calculators and the network
#     designer. Each is built and published from its own repo, into a `beta` and a
#     `live` folder, and pages load them in the browser. The beta site needs this
#     too, so it's attached from the start.
#   - jakerobb-dev-media, on media.jakerobb.dev once jakerobb_dev_media_live is
#     true: the photos.
#   - jakerobb-dev-site, on jakerobb.dev once jakerobb_dev_site_live is true.
#
# Both flags are false until their buckets are filled. Setting one back to false
# returns that hostname to Linode, for as long as Linode is still there. See "Moving
# jakerobb.dev to R2" in README.md for the order to do things in.
locals {
  jakerobb_dev_site_live  = false
  jakerobb_dev_media_live = false

  jakerobb_dev_buckets = {
    apps  = { domain = "apps.jakerobb.dev", attach = true }
    media = { domain = "media.jakerobb.dev", attach = local.jakerobb_dev_media_live }
    site  = { domain = "jakerobb.dev", attach = local.jakerobb_dev_site_live }
  }

  # Kept in step by hand with jakerobb-dev's nginx.conf, which serves the beta.
  # Next.js puts inline scripts in every page, hence 'unsafe-inline'.
  jakerobb_dev_csp = join("; ", [
    "default-src 'self'",
    "script-src 'self' 'unsafe-inline' https://apps.jakerobb.dev",
    "style-src 'self' 'unsafe-inline' https://apps.jakerobb.dev",
    "img-src 'self' data: blob: https://media.jakerobb.dev https://apps.jakerobb.dev",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ])
}

# No location hint, as for restock-radar's.
resource "cloudflare_r2_bucket" "jakerobb_dev" {
  for_each = local.jakerobb_dev_buckets

  account_id = var.cloudflare_account_id
  name       = "jakerobb-dev-${each.key}"
}

# R2 adds the DNS record for each hostname itself. It can't while the hostname has
# another one, which for jakerobb.dev means Linode's: jakerobb-dev.tf leaves those
# out once the site is live, and depends_on has them deleted first.
resource "cloudflare_r2_custom_domain" "jakerobb_dev" {
  for_each = { for k, b in local.jakerobb_dev_buckets : k => b if b.attach }

  account_id  = var.cloudflare_account_id
  bucket_name = cloudflare_r2_bucket.jakerobb_dev[each.key].name
  domain      = each.value.domain
  zone_id     = cloudflare_zone.jakerobb_dev.id
  enabled     = true
  min_tls     = "1.2"

  depends_on = [cloudflare_dns_record.jakerobb_dev]
}

# These rulesets only affect hostnames that go through Cloudflare, which the
# DNS-only records for Linode don't. A zone has one ruleset per phase, so rules for
# all three hostnames are together.

# Cloudflare caches by file extension, which leaves out HTML. This makes everything
# eligible, for as long as each object's own Cache-Control says.
resource "cloudflare_ruleset" "jakerobb_dev_cache" {
  zone_id = cloudflare_zone.jakerobb_dev.id
  name    = "jakerobb.dev cache"
  kind    = "zone"
  phase   = "http_request_cache_settings"

  rules = [
    {
      description = "Cache by each file's own Cache-Control"
      expression  = "http.host in {\"jakerobb.dev\" \"apps.jakerobb.dev\" \"media.jakerobb.dev\"}"
      action      = "set_cache_settings"
      action_parameters = {
        cache       = true
        edge_ttl    = { mode = "respect_origin" }
        browser_ttl = { mode = "respect_origin" }
      }
    }
  ]
}

# R2 sets no security headers.
resource "cloudflare_ruleset" "jakerobb_dev_headers" {
  zone_id = cloudflare_zone.jakerobb_dev.id
  name    = "jakerobb.dev response headers"
  kind    = "zone"
  phase   = "http_response_headers_transform"

  rules = [
    {
      description = "Security headers for the site"
      expression  = "http.host eq \"jakerobb.dev\""
      action      = "rewrite"
      action_parameters = {
        headers = {
          "Content-Security-Policy" = { operation = "set", value = local.jakerobb_dev_csp }
          "X-Content-Type-Options"  = { operation = "set", value = "nosniff" }
          "Referrer-Policy"         = { operation = "set", value = "strict-origin-when-cross-origin" }
          "Permissions-Policy"      = { operation = "set", value = "camera=(), microphone=(), geolocation=(), payment=()" }
        }
      }
    },
    {
      # Browsers only run a module from another site if that site allows it. This is
      # set here for everyone, not in the bucket's CORS rules, whose answer names
      # one site and could be cached and given to another (the beta).
      description = "Let any site load the apps, which are public"
      expression  = "http.host eq \"apps.jakerobb.dev\""
      action      = "rewrite"
      action_parameters = {
        headers = {
          "Access-Control-Allow-Origin" = { operation = "set", value = "*" }
          "X-Content-Type-Options"      = { operation = "set", value = "nosniff" }
        }
      }
    },
    {
      description = "Security headers for the photos"
      expression  = "http.host eq \"media.jakerobb.dev\""
      action      = "rewrite"
      action_parameters = {
        headers = {
          "X-Content-Type-Options" = { operation = "set", value = "nosniff" }
        }
      }
    }
  ]
}

# R2 serves objects only, so the page at /about/ has to be asked for as
# /about/index.html.
resource "cloudflare_ruleset" "jakerobb_dev_pages" {
  zone_id = cloudflare_zone.jakerobb_dev.id
  name    = "jakerobb.dev pages"
  kind    = "zone"
  phase   = "http_request_transform"

  rules = [
    {
      description = "Serve a folder's index.html"
      expression  = "http.host eq \"jakerobb.dev\" and ends_with(http.request.uri.path, \"/\")"
      action      = "rewrite"
      action_parameters = {
        uri = {
          path = { expression = "concat(http.request.uri.path, \"index.html\")" }
        }
      }
    }
  ]
}

# The API token needs Zone · Single Redirect · Edit for this one, so it waits until
# the site is live. Redirects run before the rewrite above.
resource "cloudflare_ruleset" "jakerobb_dev_redirects" {
  count = local.jakerobb_dev_site_live ? 1 : 0

  zone_id = cloudflare_zone.jakerobb_dev.id
  name    = "jakerobb.dev redirects"
  kind    = "zone"
  phase   = "http_request_dynamic_redirect"

  rules = [
    {
      description = "www to the bare domain"
      expression  = "http.host eq \"www.jakerobb.dev\""
      action      = "redirect"
      action_parameters = {
        from_value = {
          status_code           = 301
          preserve_query_string = true
          target_url            = { expression = "concat(\"https://jakerobb.dev\", http.request.uri.path)" }
        }
      }
    },
    {
      description = "Old addresses of the photos"
      expression  = "http.host eq \"jakerobb.dev\" and starts_with(http.request.uri.path, \"/images/\")"
      action      = "redirect"
      action_parameters = {
        from_value = {
          status_code           = 301
          preserve_query_string = true
          target_url            = { expression = "concat(\"https://media.jakerobb.dev\", http.request.uri.path)" }
        }
      }
    },
    {
      description = "Pages end with a slash"
      expression  = "http.host eq \"jakerobb.dev\" and http.request.uri.path.extension eq \"\" and not ends_with(http.request.uri.path, \"/\")"
      action      = "redirect"
      action_parameters = {
        from_value = {
          status_code           = 301
          preserve_query_string = true
          target_url            = { expression = "concat(\"https://jakerobb.dev\", http.request.uri.path, \"/\")" }
        }
      }
    }
  ]
}

# Redirects need the hostname to go through Cloudflare, and *.jakerobb.dev points
# straight at Linode. 100:: is Cloudflare's conventional address for "nothing here".
resource "cloudflare_dns_record" "jakerobb_dev_www" {
  count = local.jakerobb_dev_site_live ? 1 : 0

  zone_id = cloudflare_zone.jakerobb_dev.id
  name    = "www.jakerobb.dev"
  type    = "AAAA"
  content = "100::"
  proxied = true
  ttl     = 1 # automatic
}

output "jakerobb_dev_r2_endpoint" {
  description = "R2_ENDPOINT for jakerobb-dev, car-calculators and network-designer's publish.yml."
  value       = "https://${var.cloudflare_account_id}.r2.cloudflarestorage.com"
}
