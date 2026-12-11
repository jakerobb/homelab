# etcd / control-plane backups

**Done.** Daily `talosctl etcd snapshot` via
[`../../../scripts/etcd-snapshot-backup.sh`](../../../scripts/etcd-snapshot-backup.sh), stored on rpi5-1 (`~/backups/etcd`, 30-day
retention) and synced to a dedicated, scoped-key B2 bucket (added 2026-09-21). Restore procedure confirmed working
2026-09-21 with a full live drill against production — see
[`../../etcd-backup.md`](../../etcd-backup.md#restore) for the runbook, timeline, and quorum-safety mechanics.
Ongoing: a quarterly restore drill runs automatically (scheduled Claude task, first Saturday of Mar/Jun/Sep/Dec) — see
[`../../../.claude/skills/etcd-restore-drill/SKILL.md`](../../../.claude/skills/etcd-restore-drill/SKILL.md).
