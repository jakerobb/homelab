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
#   - restock-radar, the site, on the apex while restock_radar_live is true.
#     Setting it false takes the site down and leaves the bucket as it is.
#   - restock-radar-preview, where the site was checked end to end before going
#     live, on preview.restock-radar.dev. It's kept for trying a change the same
#     way; attach puts it back on that hostname. Left attached, it would serve an
#     ever older copy of the data in public. A probe Worker on its /api/* showed
#     that a Worker route runs in front of an R2 custom domain, so the
#     subscriber service can have /api/ on the site's own hostname.
#
# The subscriber service (restock-radar's worker/, deployed by its own
# workflow) is at the end of this file: its D1 database, Turnstile widget and
# route.
locals {
  restock_radar_live = true

  # The route that puts the subscriber service on restock-radar.dev/api/*.
  # It needs the Worker deployed first (a route needs its script) and its
  # secrets set; see restock-radar's worker/README.md. Setting it false takes
  # the service off the site and leaves its data as it is.
  restock_radar_api_live = true

  restock_radar_buckets = {
    preview = { name = "restock-radar-preview", domain = "preview.restock-radar.dev", attach = false }
    site    = { name = "restock-radar", domain = "restock-radar.dev", attach = local.restock_radar_live }
  }

  # The live server's securityHeaders (internal/api/security.go), plus what the
  # installable web app needs: worker-src for its service worker, and Turnstile
  # (its script, and the frame it shows its check in) for registering a
  # subscriber. Kept in step with that file by hand.
  restock_radar_csp = join("; ", [
    "default-src 'none'",
    "script-src 'self' https://challenges.cloudflare.com",
    "style-src 'self'",
    "img-src 'self' data:",
    "connect-src 'self'",
    "font-src 'self'",
    "frame-src https://challenges.cloudflare.com",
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

# ---------------------------------------------------------------------------
# The subscriber service for public alerts: a Worker (restock-radar-api) with a
# D1 database, on restock-radar.dev/api/*. It stores anonymous subscriber IDs,
# their devices and subscriptions; the home server pulls them from it and sends
# the pushes. Design: restock-radar's docs/todo/plan-accounts.md. The Worker's
# code and migrations are in that repo (worker/), deployed with wrangler by its
# worker-deploy.yml, so the script itself isn't managed here. Its two secrets
# (HOME_TOKEN, and TURNSTILE_SECRET from the widget below) are set with
# `wrangler secret put`, which deploys keep.

# The Cache Rule and the page rewrite above already leave /api/ alone.

# No location hint, as for the buckets. Read replication stays off: one
# primary is plenty, and the home server's change feed must read its own
# writes.
resource "cloudflare_d1_database" "restock_radar" {
  account_id = var.cloudflare_account_id
  name       = "restock-radar"
  read_replication = {
    mode = "disabled"
  }
}

# Registering a new subscriber ID needs a Turnstile token, so a script can't
# mint IDs freely. "managed" shows a challenge only when Cloudflare is unsure.
resource "cloudflare_turnstile_widget" "restock_radar" {
  account_id = var.cloudflare_account_id
  name       = "restock-radar subscribe"
  domains    = ["restock-radar.dev"]
  mode       = "managed"
}

resource "cloudflare_workers_route" "restock_radar_api" {
  count = local.restock_radar_api_live ? 1 : 0

  zone_id = data.cloudflare_zone.restock_radar_dev.id
  pattern = "restock-radar.dev/api/*"
  script  = "restock-radar-api"
}

output "restock_radar_d1_id" {
  description = "The D1 database's id: database_id in restock-radar's worker/wrangler.jsonc."
  value       = cloudflare_d1_database.restock_radar.id
}

output "restock_radar_turnstile_sitekey" {
  description = "The Turnstile widget's site key, which the web app's subscribe flow renders with (public)."
  value       = cloudflare_turnstile_widget.restock_radar.sitekey
}

output "restock_radar_turnstile_secret" {
  description = "The Turnstile widget's secret: the Worker's TURNSTILE_SECRET."
  value       = cloudflare_turnstile_widget.restock_radar.secret
  sensitive   = true
}

output "restock_radar_r2_endpoint" {
  description = "The S3 API endpoint restock-radar publishes to (its config.yaml's publish.endpoint)."
  value       = "https://${var.cloudflare_account_id}.r2.cloudflarestorage.com"
}
