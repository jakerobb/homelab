# Default-deny NetworkPolicies

**Done (2026-10-05).** Every app namespace is now default-deny in both directions, with a per-app allow-list built from
what each one talks to: the Gateway (Cilium's `ingress` entity), Prometheus scrapes, DNS, the API server, in-cluster
peers, LAN hosts by IP and port, and the internet minus RFC1918. Standard `NetworkPolicy` does the deny and
`CiliumNetworkPolicy` the allows, since the Gateway, API server, node IPs and LAN are Cilium entities. Hand-written apps
carry `manifests/<app>/networkpolicy.yaml`; chart-managed namespaces are in `manifests/network-policies/`. Not covered:
`hostNetwork` pods (Home Assistant, Matter Server, Scrypted, node-exporter, CSI node pods), `kube-system`, and `argocd`
(its chart's own policies). Details and the debugging recipe:
[`../../../argocd/README.md`](../../../argocd/README.md#networkpolicies-added-2026-10-05).
