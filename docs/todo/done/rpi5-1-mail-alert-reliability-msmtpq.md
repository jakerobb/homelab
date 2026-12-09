# rpi5-1 mail-alert reliability (msmtpq)

**Done (2026-09-25).** rpi5-1's `sendmail` is now a thin wrapper around Debian's bundled `msmtpq`
([`../../../scripts/msmtpq/`](../../../scripts/msmtpq/)), installed with `dpkg-divert` so `msmtp-mta` upgrades can't undo it. When
the relay is unreachable, cron `MAILTO` alerts (such as the etcd-backup failure alert) are queued instead of dropped,
and a `*/15` cron job flushes the queue. Kept deliberately on rpi5-1, independent of the cluster. Verified by queueing
a send through a stub that always fails, then flushing it, and by sending end-to-end through cron's real `MAILTO` path.
Details: [`../../email-alerts.md`](../../email-alerts.md#queuing-when-the-relay-is-unreachable-msmtpq).
