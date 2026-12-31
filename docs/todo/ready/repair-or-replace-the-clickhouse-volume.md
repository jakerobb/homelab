# Repair or replace the ClickHouse volume

**Priority:** high

**Found 2026-12-13** by the daily upgrade checker. SigNoz's ClickHouse volume
(`signoz/data-volumeclaim-template-chi-signoz-clickhouse-cluster-0-0-0`, zvol
`data/k8s-iscsi/pvc-c096ffa2-431f-44eb-9bbb-5ffa648f649e`, 30Gi) has carried an ext4 error flag since the October SCST
stalls (see [HexOS iSCSI target out of command memory](../done/hexos-iscsi-target-out-of-command-memory-retired.md)). The
kernel logs `error count since last fsck: 86`, with the first error at 2026-10-12 03:28 UTC (`__ext4_new_inode`) and the
last at the same time (`ext4_journal_check_start`). Every mount also logs `mounting fs with errors, running e2fsck is
recommended`. The Kernel storage error alert deliberately doesn't match these notices
([`../../../terraform/signoz/alert-kernel-storage.tf`](../../../terraform/signoz/alert-kernel-storage.tf)), so nothing
else will point at it.

**What we know:**
- A read-only `e2fsck -fn` on the NAS (2026-12-13, volume mounted and in use) reported multiply-claimed blocks and
  `directory corrupted` on inode 396554, then aborted. A check of a mounted, busy filesystem can show false errors, so
  this doesn't prove corruption, but it doesn't rule it out either.
- ClickHouse is coping: no new broken parts since 2026-11-18 and ingest is current. Its 4,109 detached parts from the
  September to November breakages (`broken-on-start`, `covered-by-broken`, `ignored`, about 1.2 GB) were dropped on
  2026-12-13, which took the volume from 82% to 78% used. A ZFS snapshot,
  `@pre-detached-drop-20261213`, was taken first; delete it once this item is done.
- SigNoz's metadata DB volume (`pvc-1bf90a21-…`) carries a similar but smaller flag (1 error, 2026-09-27). It's already
  covered in [`../../truenas-ops-access.md`](../../truenas-ops-access.md) and can be handled the same way.

**Two ways to fix it:**
1. **Replace the volume (simpler).** The data is telemetry with 14 to 30 days of retention, so losing it costs only
   history. Scale ClickHouse to 0 (pause auto-sync on `root` and `signoz` first), delete the PVC, and let the
   StatefulSet create a new one. This is also the moment to raise `clickhouse.persistence.size` in
   [`../../../argocd/apps/signoz/application.yaml`](../../../argocd/apps/signoz/application.yaml) (for example to
   40Gi), since 30Gi is running at about 78%. Check that the SigNoz schema migrator recreates the tables on an empty
   volume, and that dashboards and alerts (in Terraform and SigNoz's own DB, not ClickHouse) are unaffected.
2. **Repair in place (keeps history).** Follow "What it's for: filesystem checks on a PVC" in
   [`../../truenas-ops-access.md`](../../truenas-ops-access.md): snapshot the zvol, scale ClickHouse to 0 with auto-sync
   paused, then run `e2fsck -f -p` (or `-y`) from a privileged pod on a worker that logs in to the LUN with `iscsiadm`
   and never mounts it. The target keeps the zvol open, so it can't be done from the NAS. Nothing sets up that pod
   today, so this is the bigger job, though the pod would be reusable for the next volume.

**Done when:** the volume mounts without `mounting fs with errors`, `talosctl dmesg` on its node shows no `error count
since last fsck` for it, and the `@pre-detached-drop-20261213` snapshot is gone.
