# Remove Multus and the Studio's Security VLAN NIC

**Priority:** high

They existed only to put Keystone on the Security VLAN. It now has a LoadBalancer address on the Server VLAN instead (see
[Moving Keystone off Multus](../../../argocd/README.md#moving-keystone-off-multus)), and nothing else uses them. Do this
once Keystone has run at the new address for a few days, including a move to `talos-worker-1` and back.

Order matters in two places. The kubelet keeps using Multus's CNI config after its DaemonSet is gone, so new pods on the
Studio would fail. And Talos runs DHCP on any NIC its config doesn't mention, so a Security VLAN NIC without its bridge
takes a default route and the node goes `NotReady`.

1. Drain `talos-worker-studio`.
2. Remove Multus: delete `/etc/cni/net.d/00-multus.conf` on the node (a privileged pod with the hostPath), then
   `argocd/apps/multus/` and `manifests/multus/`. If the DaemonSet writes the file again before it's gone, delete the file
   once more.
3. Set Cilium's `cni.exclusive` back to its default in [`values.yaml`](../../../talos/cilium/values.yaml), sync Cilium
   and restart the Studio's agent.
4. Delete the CRD, then `manifests/multus-crds/`.
5. Take the second NIC off the VM: `BRIDGE_IF2` and `VM_MAC2` in
   `scripts/studio-worker/com.jakerobb.talos-worker-studio.plist`, and the code for it in `scripts/talos-vm-host/run-vm.sh`.
   Reinstall the LaunchDaemon, which restarts the VM.
6. With the NIC gone, remove `br-sec` and the `enp0s8` and `br-sec` sysctls from the node's machine config and
   `talos/patches/workers/worker-studio.yaml`, and delete `talos/patches/studio-security-vlan.yaml`.
7. Delete the Mac's `Security` VLAN interface (`networksetup -deleteVLAN`).
8. Uncordon the node, and check that a new pod on it starts and gets an address.
9. In `argocd/README.md`, delete the Multus section and "Moving Keystone off Multus".
