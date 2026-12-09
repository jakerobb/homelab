# ESO auto-restart on a wedged 1Password client

**Done (2026-10-07).** [`../../../manifests/eso-restarter/README.md`](../../../manifests/eso-restarter/README.md), a CronJob every 5
minutes, restarts ESO when its 1Password client is wedged (`wasm error: out of bounds memory access` in ExternalSecret
events; root cause in [ESO 1Password wedged-client fix](../future/eso-1password-wedged-client-fix.md)). It publishes a "restarting" ntfy notice, then replaces it (same sequence id) with
"ESO is back" once the ExternalSecrets resync. The `ExternalSecretNotSynced` alert text now says so. Not yet exercised
by a real wedge, so check the first one (see [ESO 1Password wedged client](../watching/eso-1password-wedged-client.md)).
