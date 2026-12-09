# NAS app backups copied offsite to B2 (2026-11-09)

**Done.** The Home Assistant, Scrypted, change-detection and restock-radar backups on `data/k8s-nfs` now go to a private B2 bucket
(`jakerobb-homelab-nas-backups`) from a daily TrueNAS Cloud Sync task, with a 30-day lifecycle rule so a bad sync can be undone.
The first run copied 72 files (843.8 MiB) and a restored Home Assistant tarball matched its source. Two things differed from the
plan: TrueNAS 25.10.7's rclone (v1.70.2) authorizes against B2's v1 API, which Backblaze rejects for these keys with
`400 ... not supported on API version number 1`, so the credential is an S3 one on B2's S3 endpoint; and the bucket-scoped key needs
`listAllBucketNames` as well as `listBuckets`, or the S3 `ListBuckets` call returns `403 not entitled`. Details and the restore proof
are in [`../../nas-offsite-backup.md`](../../nas-offsite-backup.md).
