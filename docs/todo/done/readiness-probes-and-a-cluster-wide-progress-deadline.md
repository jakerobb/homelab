# Readiness probes everywhere we can, and a cluster-wide progress deadline

**Done (2026-10-18).** Of 65 workloads, 38 had a readiness probe on every container; the rest were audited. Probes were added
where an endpoint was verified on the live pod and doesn't depend on anything external: ntfy, ntfy-alertmanager, searxng,
unpoller, network-optimizer (main container), InfluxDB, and, through ArgoCD's own values, its ApplicationSet controller,
notifications controller and Redis. Kubernetes has no cluster-wide setting for `progressDeadlineSeconds` (hardcoded 600s), so a
built-in `MutatingAdmissionPolicy` (GA in this cluster's v1.37) now lowers it to 180s for every Deployment that doesn't set its
own, with an annotation override for Helm charts, used for hubble-relay (98s to Ready, measured once during the Cilium sync that
restarted every agent). Start times were measured on all 49 Deployments: 48 are 1 to 55s. Fast apps got 60s; Home Assistant, Scrypted, zigbee2mqtt, matter-server, InfluxDB and
network-optimizer got longer values because their own startup budgets reach or exceed 180s. Home Assistant's and Scrypted's
were 10 minutes (sized for the 2026-10-01 cutover) and were cut to 5 and 3 after checking 10 days of real start times (25 to 55s
and 27s); zigbee2mqtt's, matter-server's and InfluxDB's 5 minutes were cut to 2, 2 and 3 the same day (9s, 19s and about 10s to
Ready on one recorded start each; InfluxDB logs "Listening" 2s after it starts, with 14GB in 131 shards). All of it rolled out cleanly: the probes and
the policy were synced that day, the budget cut went out with its merge, every pod came back Ready, and a test message through
ntfy went out. The policy was tested live on a scratch
namespace (the test found a flaw, fixed before merging) and everything was checked against the cluster with read-only
diffs. What was skipped and why is in [`../../../argocd/README.md`](../../../argocd/README.md#readiness-probes-and-a-cluster-wide-progress-deadline-added-2026-10-18).
