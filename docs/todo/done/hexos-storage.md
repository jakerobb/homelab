# HexOS storage

**Done — started 2026-09-13, iSCSI path completed 2026-09-15.**
Pool (`data`, ~4TB usable — the T500 ended up as a dedicated ZFS log device rather than striped capacity, see
[`../../hexos-install.md`](../../hexos-install.md#6-pool--share-setup-gui-only-hexos))
created, iSCSI service enabled with a Portal + Initiator Group configured. Both Talos workers upgraded in place
(`talosctl upgrade`) to a schematic with the `siderolabs/iscsi-tools`
extension, plus a `kubelet.extraMounts` patch for `/etc/iscsi`/`/var/lib/iscsi`
(kubelet runs in its own mount namespace on Talos and doesn't see host paths by default, even real ones) — see
[`../../../talos/README.md`](../../../talos/README.md#iscsi-tools-extension-added-2026-09-15).
`democratic-csi` (TrueNAS iSCSI driver) deployed via ArgoCD against
`data/k8s-iscsi` — see
[`../../../argocd/apps/democratic-csi/application.yaml`](../../../argocd/apps/democratic-csi/application.yaml). Verified end-to-end with a throwaway
PVC: dynamic provisioning, and clean detach/reattach with data intact when force-moved to the other worker node.
`hexos-iscsi` is now the cluster's **default StorageClass**
(`local-path-provisioner` demoted, kept around for node-local use cases). Authelia migrated onto it as the first real
workload (clean start, not a data migration — see `argocd/apps/authelia/application.yaml`).

Also found and fixed a real bug along the way, unrelated to HexOS itself but uncovered by finally exercising external
Gateway access post-migration: the Cilium `CiliumL2AnnouncementPolicy` had a hardcoded `interfaces: [^eth0$]`
that never matched the Talos workers' actual `ens18` NIC, so the LB IP silently never answered ARP — see
[`../../../talos/README.md`](../../../talos/README.md#ingress-gateway-api-decided-and-deployed-2026-09-13)
(gotcha entry, 2026-09-15).

**P3 Plus data restored from B2 and verified (2026-09-20).** Mounted the
`data/shared` NFS export (see [`../../hexos-install.md`](../../hexos-install.md#6-pool--share-setup-gui-only-hexos))
on the Intel MacBook Pro and ran `rclone copy p3plus-b2:p3plus-archive-temp`
down onto it (~14h50m for 1.33TiB/318821 files — mostly small Photos Library files, which dominate transfer time far
more than raw bandwidth). `rclone
check` afterward: 0 differences, 318821 matching files.

**NFS / ReadWriteMany path completed (2026-09-25).** `hexos-nfs` `StorageClass` from a second democratic-csi release
([`../../../argocd/apps/democratic-csi-nfs/application.yaml`](../../../argocd/apps/democratic-csi-nfs/application.yaml), `freenas-api-nfs` driver):
one dataset + export per PVC under `data/k8s-nfs`, `maproot=root` + `0777`, Server-VLAN-only exports, `Retain`, NFSv4.2,
same SELinux `context=` label and standalone registrar as the iSCSI release. Existing data (`data/shared`) is reached via
a static PV through the same driver instead. Usage, caveats, and the verification procedure are in
[`../../nfs-storage.md`](../../nfs-storage.md). Verified end-to-end on deploy: two pods on different workers (one
non-root with `fsGroup`, one root) reading each other's files, root `chown` working, refquota enforced at the PVC size
(`Disk quota exceeded` with incompressible data — zeros compress away and don't hit it), dataset/share comments set to
`<namespace>/<pvc>`, a read-only static PV on `data/shared` from the third worker with `supplementalGroups: [3003]`, no
AVC denials on any worker, and the driver's `DeleteVolume` removing its dataset and export cleanly.

The earlier idea of moving InfluxDB's datastore onto `hexos-iscsi` is now moot — the Compose observability stack
(InfluxDB included) isn't being lifted into the cluster as-is; it's superseded by the in-cluster metrics stack instead.
