# NetworkOptimizer (Compose workload migration)

**Done (2026-09-28).** The `optimizer` and `network-optimizer-speedtest` Compose services now run as one two-container
pod ([`../../../manifests/network-optimizer/`](../../../manifests/network-optimizer/)). The SQLite data was copied into a
`hexos-iscsi` PVC. The web UI is at `optimizer.jakerobb.org` through the Gateway, with login federated to Authelia over
the app's own OIDC support rather than forward-auth. The speed test and iperf3 server bypass the Gateway on a dedicated
L2 LoadBalancer IP (`192.168.102.129`, `speedtest.jakerobb.org`). Workers now carry a
`homelab.jakerobb.org/nic-speed-mbps` label; the pod prefers 10GbE nodes, and a new 10GbE-only L2 policy keeps the MBP
from announcing that IP. Evaluated the same day and kept. iperf3 reaches about 9 Gbps each way from a 10GbE client, and
host networking measured no faster. Path analysis works once `HOST_IP` is the node's IP; the one remaining gap is an
upstream bug with VMs behind a Proxmox host. Details:
[`../../../argocd/README.md`](../../../argocd/README.md#networkoptimizer-migrated-from-docker-compose-2026-09-28).
