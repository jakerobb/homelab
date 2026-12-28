# Gateway API CRDs 1.6.2 -> 1.7, together with Cilium 1.21

**Waiting on:** a stable Cilium 1.21 release ([releases](https://github.com/cilium/cilium/releases)). As of 2026-12-27 the
newest is `v1.21.0-pre.5`, and there's no published date. Until then, don't suggest upgrading the Gateway API CRDs on
their own.

**Why they go together:** Cilium 1.20.6, the version we run, is built, tested and documented against Gateway API v1.6.3.
Support for 1.7 landed on Cilium's `main` on 2026-12-15 ([cilium#50477](https://github.com/cilium/cilium/pull/50477)),
and its upgrade notes there say the next version *requires* the v1.7.0 CRDs. Gateway API 1.7.1 on Cilium 1.20 would
probably work, but nobody tests that pairing, all our ingress depends on it, and we use none of the new features.
v1.6.3 isn't worth installing either: its CRD schemas are identical to v1.6.2's.

**The security fix in v1.7.1 doesn't make this urgent.**
[GHSA-mgfg-vvp2-32xf](https://github.com/kubernetes-sigs/gateway-api/security/advisories/GHSA-mgfg-vvp2-32xf) (HTTP
request smuggling) affects `ExternalAuth` filters whose `allowedResponseHeaders` is empty or lists control headers such as
`Content-Length`. All 20 of ours, checked 2026-12-27, list only `remote-user`, `remote-groups`, `remote-name` and
`remote-email`, which is the mitigation the advisory recommends. Any new Authelia-protected route must set the same list.

**When 1.21 is out:**

1. Re-read Cilium 1.21's upgrade notes for the Gateway API version it requires, and do the "Before bumping" checks in
   [`../../../talos/README.md`](../../../talos/README.md#cilium-version-management).
2. Install that version's experimental-channel CRDs just before the Cilium upgrade:
   `kubectl apply --server-side --force-conflicts -f .../experimental-install.yaml`, with `--dry-run=server` first. v1.7.1
   passed that dry run in a single pass on 2026-12-27. It keeps every API version we use, and the fields it removes or
   renames (`sessionPersistence`) aren't ones we set.
3. Upgrade Cilium and run `talos/cilium/validate.sh`, then check that the Gateway is `Programmed`, an Authelia-protected site asks for a login, and the
   `lan-routes` sites that use a `BackendTLSPolicy` (`kvm`, `proxmox`) load.
4. Update the CRD version and the "experimental channel" reasoning in
   [`../../../talos/README.md`](../../../talos/README.md#ingress-gateway-api-decided-and-deployed-2026-09-13). The
   reasoning there is from Cilium 1.19: 1.20 needs only `v1` of `TLSRoute`. We still need the experimental channel for the
   `ExternalAuth` filter.
