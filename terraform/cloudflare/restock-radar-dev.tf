# restock-radar.dev: the public Restock Radar site, served from Cloudflare R2.
# The server at home publishes a static snapshot of its read API to a bucket
# after every poll (github.com/jakerobb/restock-radar, docs/static-publish-plan.md),
# and Cloudflare serves the bucket on this domain, so visitors never reach the
# home network. The deployment's side is manifests/restock-radar/ and the
# restock-radar section of argocd/README.md.
#
# The domain was registered with Cloudflare, which made its zone, so the zone is
# read here rather than managed (no records of its own: R2's custom domains add
# theirs).
#
# Two buckets:
#   - restock-radar-preview, on preview.restock-radar.dev, for trying a publish
#     end to end before anything goes live. /api/* there runs a probe Worker,
#     which showed that a Worker route runs in front of an R2 custom domain, so
#     the subscriber service can have /api/ on the site's own hostname.
#   - restock-radar, the site. It gets the apex only when restock_radar_live is
#     true, once the public UI has been checked on the preview hostname.
locals {
  restock_radar_live = false

  restock_radar_buckets = {
    preview = { name = "restock-radar-preview", domain = "preview.restock-radar.dev", attach = true }
    site    = { name = "restock-radar", domain = "restock-radar.dev", attach = local.restock_radar_live }
  }

  # The live server's securityHeaders (internal/api/security.go), plus what the
  # installable web app needs (worker-src for its service worker). Kept in step
  # with that file by hand.
  restock_radar_csp = join("; ", [
    "default-src 'none'",
    "script-src 'self'",
    "style-src 'self'",
    "img-src 'self' data:",
    "connect-src 'self'",
    "font-src 'self'",
    "manifest-src 'self'",
    "worker-src 'self'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ])
}

data "cloudflare_zone" "restock_radar_dev" {
  filter = {
    account = { id = var.cloudflare_account_id }
    name    = "restock-radar.dev"
  }
}

# No location hint: R2 places a bucket near the request that creates it (the
# jump box, so North America), and the site is read through Cloudflare's cache.
resource "cloudflare_r2_bucket" "restock_radar" {
  for_each = local.restock_radar_buckets

  account_id = var.cloudflare_account_id
  name       = each.value.name
}

resource "cloudflare_r2_custom_domain" "restock_radar" {
  for_each = { for k, b in local.restock_radar_buckets : k => b if b.attach }

  account_id  = var.cloudflare_account_id
  bucket_name = cloudflare_r2_bucket.restock_radar[each.key].name
  domain      = each.value.domain
  zone_id     = data.cloudflare_zone.restock_radar_dev.id
  enabled     = true
  min_tls     = "1.2"
}

# The web app shares its origin with the data and needs no CORS. The store
# apps (Capacitor) fetch from their own origins.
resource "cloudflare_r2_bucket_cors" "restock_radar" {
  for_each = local.restock_radar_buckets

  account_id  = var.cloudflare_account_id
  bucket_name = cloudflare_r2_bucket.restock_radar[each.key].name
  rules = [
    {
      allowed = {
        methods = ["GET", "HEAD"]
        origins = ["capacitor://localhost", "https://localhost"]
      }
      max_age_seconds = 86400
    }
  ]
}

# Cloudflare caches by file extension and leaves JSON and HTML alone by
# default. This makes everything but /api/ eligible, for as long as each
# object's own Cache-Control says: latest.json 30 seconds, snapshot files a
# year (immutable), the UI's index.html no-cache.
resource "cloudflare_ruleset" "restock_radar_cache" {
  zone_id = data.cloudflare_zone.restock_radar_dev.id
  name    = "restock-radar cache"
  kind    = "zone"
  phase   = "http_request_cache_settings"

  rules = [
    {
      description = "Cache the site by its own Cache-Control, except /api/"
      expression  = "not starts_with(http.request.uri.path, \"/api/\")"
      action      = "set_cache_settings"
      action_parameters = {
        cache       = true
        edge_ttl    = { mode = "respect_origin" }
        browser_ttl = { mode = "respect_origin" }
      }
    }
  ]
}

# R2 serves no security headers, and there's no server in front of it to add
# them, so they're set here.
resource "cloudflare_ruleset" "restock_radar_headers" {
  zone_id = data.cloudflare_zone.restock_radar_dev.id
  name    = "restock-radar response headers"
  kind    = "zone"
  phase   = "http_response_headers_transform"

  rules = [
    {
      description = "Security headers, as the live server sets them"
      expression  = "true"
      action      = "rewrite"
      action_parameters = {
        headers = {
          "Content-Security-Policy"      = { operation = "set", value = local.restock_radar_csp }
          "X-Content-Type-Options"       = { operation = "set", value = "nosniff" }
          "X-Frame-Options"              = { operation = "set", value = "DENY" }
          "Referrer-Policy"              = { operation = "set", value = "no-referrer" }
          "Cross-Origin-Opener-Policy"   = { operation = "set", value = "same-origin" }
          "Cross-Origin-Resource-Policy" = { operation = "set", value = "same-origin" }
          "Permissions-Policy"           = { operation = "set", value = "camera=(), microphone=(), geolocation=(), payment=()" }
        }
      }
    }
  ]
}

# R2 serves objects only, not even an index.html for /, and the UI's pages have
# real paths (/p/us/<slug>, /plan). So a path without a file extension, outside
# /api/, is answered with /index.html, the rule the LAN server's own UI handler
# follows (internal/webui in the app), and a shared link or a reload opens the
# page. Every page shares the one index.html, which the app publishes no-cache.
resource "cloudflare_ruleset" "restock_radar_pages" {
  zone_id = data.cloudflare_zone.restock_radar_dev.id
  name    = "restock-radar pages"
  kind    = "zone"
  phase   = "http_request_transform"

  rules = [
    {
      description = "Serve the UI's pages from index.html"
      expression  = "http.request.uri.path.extension eq \"\" and not starts_with(http.request.uri.path, \"/api/\")"
      action      = "rewrite"
      action_parameters = {
        uri = {
          path = { value = "/index.html" }
        }
      }
    }
  ]
}

# The probe answers /api/* on the preview hostname with its own name. If
# https://preview.restock-radar.dev/api/probe returns that, a route runs in front
# of an R2 custom domain and the subscriber service can live at /api/ on the
# site's hostname; if it returns R2's 404, it needs its own (api.restock-radar.dev).
resource "cloudflare_workers_script" "restock_radar_api_probe" {
  account_id         = var.cloudflare_account_id
  script_name        = "restock-radar-api-probe"
  main_module        = "worker.js"
  compatibility_date = "2026-12-01"
  content            = <<-EOT
    export default {
      async fetch(request) {
        const { pathname } = new URL(request.url);
        return Response.json(
          { worker: "restock-radar-api-probe", path: pathname },
          { headers: { "Cache-Control": "no-store" } },
        );
      },
    };
  EOT
}

resource "cloudflare_workers_route" "restock_radar_api_probe" {
  zone_id = data.cloudflare_zone.restock_radar_dev.id
  pattern = "preview.restock-radar.dev/api/*"
  script  = cloudflare_workers_script.restock_radar_api_probe.script_name
}

output "restock_radar_r2_endpoint" {
  description = "The S3 API endpoint restock-radar publishes to (its config.yaml's publish.endpoint)."
  value       = "https://${var.cloudflare_account_id}.r2.cloudflarestorage.com"
}
