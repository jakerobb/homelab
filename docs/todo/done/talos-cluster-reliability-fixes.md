# Talos cluster reliability fixes

**Done.** A handful of silent (Healthy-looking but actually broken) issues found and fixed on the existing cluster,
each with its root cause and rationale written up in [`../../../talos/README.md`](../../../talos/README.md):

- **Kubernetes discovery registry** — two control planes had cluster discovery entirely broken (Kubernetes 1.32+
  tightened node RBAC in a way that broke Talos's legacy discovery mechanism); fixed by disabling it in favor of
  the `service` registry.
- **kube-scheduler / kube-controller-manager metrics** — both bound to `127.0.0.1` by Talos's own default, so
  Prometheus couldn't scrape either one; fixed by explicitly binding `0.0.0.0` (still TLS/auth-protected, so this
  doesn't remove any auth).
- **Control-plane VIP** (`192.168.102.10`) — floats across all 3 control planes via Talos's built-in VIP feature,
  so `kubectl`/OpenLens no longer drop their connection when a single control-plane node restarts.
- **Container log size limits** — made kubelet's previously-implicit `containerLogMaxSize`/`containerLogMaxFiles`
  explicit rather than relying on defaults.
- **Machine-config `install.image` drift** — found stale on all 5 nodes (harmless day-to-day); fixed on both
  workers, deliberately left stale on control planes rather than papered over with a value that would be a
  landmine if it were ever actually used to reinstall one — see talos/README.md for why.
