# Clean up orphaned PVs

**Done (2026-09-27).** A daily CronJob,
[`../../../manifests/pv-janitor/README.md`](../../../manifests/pv-janitor/README.md), deletes PersistentVolumes that have been Released
(their PVC deleted) for 30 days, after a 7-day warning through ntfy. Every StorageClass uses `reclaimPolicy: Retain` so
an accidental prune can't destroy data, which meant deliberately deleted PVCs left their PVs and backing storage behind
forever. The job never deletes a PV itself: it switches the PV to `reclaimPolicy: Delete`, and the provisioner that
created it removes the zvol on HexOS or the directory on the node, then the PV. That was tested on both provisioners,
and the job was tested end to end on a throwaway volume. Opt out per PV with the annotation
`homelab.jakerobb.org/pv-janitor-keep=true`; the README also covers recovering data from a Released PV.
