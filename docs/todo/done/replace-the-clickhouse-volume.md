# Replace the ClickHouse volume

**Done (2027-01-01).** SigNoz's ClickHouse runs on a new 40Gi volume (PV `pvc-d515d3d4-7c97-48d9-9675-3ad1901b3c42`) with
all its telemetry. The old 30Gi one (PV `pvc-c096ffa2-431f-44eb-9bbb-5ffa648f649e`) had carried 86 ext4 errors since the
October SCST stalls (see [HexOS iSCSI target out of command memory](hexos-iscsi-target-out-of-command-memory-retired.md))
and was 80% full.

**Why a copy.** A file copy leaves filesystem damage behind, and the data itself was sound: ClickHouse could read every row.
Starting empty would have been more work, because ZooKeeper still holds the old tables' replica records.

**How:**

1. Created a 40Gi PVC under a temporary name, and a pod on ClickHouse's node that mounted the old volume read-only and the
   new one beside it. (Both are `ReadWriteOnce`, which allows several pods on one node.)
2. Mirrored the files while ClickHouse ran (17.9 GB in 3 minutes, limited to 100 MB/s), then ran a catch-up pass. Skipped:
   the contents of `detached/`, temporary parts, and the parts of the `system` log tables. Those tables' folders and
   `format_version.txt` files were kept, so that ClickHouse could still load them, empty.
3. Scaled the ClickHouse StatefulSet to 0, took a ZFS snapshot, and ran a final pass that also deletes files that are gone
   from the source. It took 5 seconds, and a repeat found nothing to copy. ArgoCD doesn't manage the StatefulSet, and the
   operator left it alone, so auto-sync didn't need pausing.
4. Deleted both PVCs (every PV is `Retain`), removed the new PV's `claimRef`, and recreated the original PVC name with
   `volumeName` set to the new PV. Scaled back to 1.

ClickHouse was down for about 90 seconds. The collectors held their data and sent it afterwards, so there's no gap.

**Checked afterwards:** 348 of 363 table partitions had identical row counts. The rest were still receiving data, or had been
merged or expired. Every row of every table read back cleanly, no replica was read-only, and the new volume mounts without
ext4 errors.

**What to know next time:** even at 100 MB/s, the copy set off `ISCSIVolumeIOStall` for its node. Nothing else on the node
stalled.

**The old volume** is Released, and is the way back. [`pv-janitor`](../../../manifests/pv-janitor/README.md) deletes it after
30 days, with a warning a week ahead. It has snapshots (`@pre-detached-drop-20261213`, `@pre-volume-swap-20270101` and
others), and the janitor hasn't been tried on a volume that does, so check that the zvol is really gone afterwards.

SigNoz's metadata DB volume (`pvc-1bf90a21-…`) still carries a harmless error flag; see
[`../../truenas-ops-access.md`](../../truenas-ops-access.md).
