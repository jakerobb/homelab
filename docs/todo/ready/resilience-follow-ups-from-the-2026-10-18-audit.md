# Resilience follow-ups from the 2026-10-18 audit

**Priority:** low

Found while checking what the alerts and the cluster's history show. The alerts bundle that came out of it is in
[Platform alerts](../done/platform-alerts-certificate-expiry-flapping-containers.md); these are what's left.

- **ntfy delivery isn't verified.** The Healthchecks heartbeat covers Prometheus and Alertmanager but skips ntfy-alertmanager and
  ntfy. A small CronJob could publish a message, poll to confirm ntfy stored it, and ping a second Healthchecks check.
- **Optional: a B2-side freshness check.** The Cloud Sync failure alert is live (see [Alert when the NAS's Cloud Sync fails](../done/alert-when-the-nass-cloud-sync-fails.md)); it can't notice a sync
  that succeeds but copies nothing new. A check that the newest object in the bucket is under 36 hours old would.
