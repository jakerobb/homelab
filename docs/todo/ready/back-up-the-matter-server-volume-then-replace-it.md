# Back up the Matter server volume, then replace it

**Priority:** high

**Found 2026-12-22** by the daily upgrade checker. The Matter server's volume (`matter-server/matter-server-data`, zvol
`data/k8s-iscsi/pvc-ec8f008a-787b-4515-abbc-5ca3625d9218`, 1Gi, 3.7 MB used) has an ext4 error flag, and nothing backs it
up on a schedule. It holds the Matter fabric, including its private keys: losing it means re-commissioning every Matter
device ([`../../../manifests/matter-server/pvc.yaml`](../../../manifests/matter-server/pvc.yaml)).

**What we know:**
- The kernel logs `error count since last fsck: 1` for it, with the one error at 2026-11-18 11:42 UTC
  (`ext4_journal_check_start`). The mount on 2026-12-18 also logged `mounting fs with errors, running e2fsck is
  recommended`. The cause of the error hasn't been looked into. The Kernel storage error alert deliberately doesn't match
  these notices, as with [the ClickHouse volume](repair-or-replace-the-clickhouse-volume.md).
- Nothing is visibly wrong: the server is running, and a day of its logs shows no I/O or read-only errors. No `e2fsck` has
  been run, so we don't know whether anything is damaged.
- The copies that exist are all by hand: a tarball on rpi5-1 from before the matter.js move
  (`~/backups/matter-server-data-pre-matterjs-20261030-124812.tar`), and ZFS snapshots from maintenance work, the newest
  being `@pre-proxmox-upgrade-20261217`. The snapshots are on the same single disk as the volume. The B2 copy
  ([`../../nas-offsite-backup.md`](../../nas-offsite-backup.md)) covers only `hexos-nfs` volumes, not iSCSI ones.

**1. Add a nightly backup.** Copy the pattern in
[`../../../manifests/homeassistant/cronjob-backup.yaml`](../../../manifests/homeassistant/cronjob-backup.yaml): a CronJob
that mounts the data read-only on the pod's node, and writes 14 days of tarballs to a new `matter-server-backups` PVC on
`hexos-nfs`. Differences:
- Leave out `lost+found`, `credentials` (the old Python server's certificate cache) and `.restored`. The deployment's
  `restore` init container waits for `.restored`, so a restore has to create it last, as a separate step.
- Set `umask 077`, because the archive holds the fabric's private keys.
- Schedule it before 05:30, when the Cloud Sync task runs. That task copies everything under `data/k8s-nfs`, so the
  tarballs reach B2 with no extra setup. It also means the keys do, so check whether the task has client-side encryption
  on, and decide whether that matters.
- The server is running while the files are copied. Check that a restored archive starts cleanly before relying on it
  (step 2 does that).

Add the new volume to the table in `nas-offsite-backup.md`, and confirm the first tarball lists cleanly and shows up in B2.

**2. Replace the volume.** At this size, that's simpler than an in-place `e2fsck`, which needs a privileged iSCSI pod that
doesn't exist yet ([`../../truenas-ops-access.md`](../../truenas-ops-access.md)). Matter devices are unavailable in Home
Assistant while it's down.
1. Pause auto-sync on `root` and `matter-server`, and scale the Deployment to 0.
2. With the server stopped, take a ZFS snapshot of the zvol and a final tarball. Check that the tarball lists cleanly and
   that the fabric JSON in it parses.
3. Check that the PV's reclaim policy is `Retain`, so the old volume stays as the rollback. Then delete the PVC, recreate it
   from the manifest, and scale back to 1. The pod waits at `Init:0/1`.
4. Extract the tarball into `/store` in the `restore` container, then create `/store/.restored`.
   [`../../../scripts/matter-server-cutover/restore.sh`](../../../scripts/matter-server-cutover/restore.sh) does these two
   steps from a directory (`OLD=<dir>`).
5. Check that the devices come back in Home Assistant, then turn auto-sync back on.

Never run two servers on the same fabric, including to test a restore.

**Done when:** a nightly tarball is landing on `hexos-nfs` and in B2, the server is running from a restored copy on the new
volume, and `talosctl dmesg` on its node shows no `mounting fs with errors` for it.
