# Alert when the NAS's Cloud Sync fails (2026-11-09)

**Done.** The `NAS app backups to B2` task's post-script pings a Healthchecks.io check (period 1 day, grace 4 hours). TrueNAS runs a
Cloud Sync post-script only after rclone exits 0, so the ping means the last run succeeded, and a failed run or a run that never
happened both stop it and trigger an email. The check reports "up" after a manual run. Setup and the alarm test are in
[`../../nas-offsite-backup.md`](../../nas-offsite-backup.md#failure-alert-healthchecksio). Not covered: a sync that succeeds but
copies nothing new (see the optional B2-side check in [Resilience follow-ups](../ready/resilience-follow-ups-from-the-2026-10-18-audit.md)).
