# ESO 1Password wedged client (eso-restarter)

**Why:** the `onepasswordSDK` provider can wedge after a transient network error, and every ExternalSecret then fails with
`wasm error: out of bounds memory access` until the ESO pod restarts (it hit on 2026-09-30). The cause is upstream, tracked
in [ESO 1Password wedged-client fix](../future/eso-1password-wedged-client-fix.md). Until it's fixed, `manifests/eso-restarter/` restarts ESO
automatically when it sees the signature (added 2026-10-07). It hasn't fired for real yet, so the first real wedge is also
the first test of its detection and its "ESO is back" ntfy update.

**Check:**
```bash
ssh jakerobb@rpi5-1.lan 'kubectl -n eso-restarter logs "$(kubectl -n eso-restarter get pods --sort-by=.metadata.creationTimestamp -o name | tail -1)"; kubectl get externalsecret,clustersecretstore -A --no-headers | grep -v True; kubectl -n external-secrets get pods --no-headers'
```
The log's last line says whether any wedge events were seen since the current ESO pod started. Also compare the
`external-secrets` pod's age and restarts against the previous run: a pod younger than a day, or a restart count that went
up, means ESO was restarted (by the restarter, a rollout or a node move).

**Healthy:** the log says "none (no wedge events since the current pod started)", every ExternalSecret and the
ClusterSecretStore are Ready (the `grep -v True` prints nothing), and the ESO pods have no unexplained restarts.

**Trouble:** a wedge event in the log, or any ExternalSecret not Ready. Report when it happened, whether ESO recovered on its
own, and what the ntfy messages said (the restarter posts a "restarting" notice and an "ESO is back" update to
`homelab-alerts`). Then do the review the [Future item](../future/eso-1password-wedged-client-fix.md) asks for: did the detection and the notices behave, and record the
outcome in [Done](../done/README.md). If the restarter itself failed (its Jobs show `Failed`), that is worse than the wedge.

**Retire when:** the upstream fix is in the running ESO version and `manifests/eso-restarter/` is removed (the Future
item says how).
