# Keep the Pi 5 NIC mitigation on the Pis

**Priority:** high

**Found 2026-12-16** by the daily upgrade checker. The `rpi5-nic-mitigation` DaemonSet
([`talos/patches/control-plane/nic-watchdog-mitigation.yaml`](../../../talos/patches/control-plane/nic-watchdog-mitigation.yaml))
selects `kubernetes.io/arch: arm64`, on the assumption (in its comment and in
[talos/README.md's "Pi 5 NIC watchdog mitigation"](../../../talos/README.md#pi-5-nic-watchdog-mitigation-added-2026-09-18))
that every arm64 node is a Raspberry Pi 5. `talos-worker-studio`, the Mac Studio's arm64 VM, broke that on 2026-11-07.
Its NIC is `enp0s2`, not `end0`, so the pod there does nothing but log `netlink error: No such device` and `no device
matches name` every 30 seconds: 5,760 lines a day.

Two smaller problems in the same place:

- **The live DaemonSet is behind the repo.** It's applied by hand with `kubectl`, not by ArgoCD, so Renovate's bumps
  never reach it: the cluster still runs `nicolaka/netshoot:v0.16`, while the repo has had v0.17 since #850.
- **It may no longer be needed in this form.** The Pi fork's v1.14.8-3 kernel (on every Pi since the 2026-12-16 rollout)
  adds its own `net-macb-shorten-the-TX-watchdog-on-PCIe-attached-GEM` patch and leaves out the EEE support patches.
  Not a reason to drop the mitigation yet (its README section notes the original symptom was never recorded), just
  worth a look while here.

## Fix

1. Give the Pis a label of their own, and select on it. A `machine.nodeLabels` entry such as
   `homelab.jakerobb.org/board: rpi5`, in the control-plane patches and `patches/workers/worker-3.yaml`, follows the
   existing `nic-speed-mbps` label (see talos/README.md's "Node NIC-speed labels"), and keeps working when another
   non-Pi arm64 node joins. Excluding `talos-worker-studio` by hostname is quicker but breaks the same way next time.
2. Change the DaemonSet's `nodeSelector` to that label, and fix its comment and the talos/README.md section.
3. Apply it (`kubectl apply -f`), which also brings the image up to the repo's v0.17. Consider moving
   `node-tuning-namespace.yaml` and this DaemonSet under ArgoCD so they stop drifting (see
   [Move the remaining hand-applied CRDs under ArgoCD](move-the-remaining-hand-applied-crds-under-argocd.md) for the
   same problem with CRDs).

## Check

`kubectl -n node-tuning get pods -o wide` shows one pod on each of the four Pis and none on `talos-worker-studio`;
`kubectl -n node-tuning get ds rpi5-nic-mitigation -o jsonpath='{..image}'` matches the repo; and
`ethtool --show-eee end0` / `ethtool -k end0 | grep segmentation` (from one of the pods) still show EEE and TSO/GSO off.
