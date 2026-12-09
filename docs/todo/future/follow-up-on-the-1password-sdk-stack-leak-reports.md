# Follow up on the 1Password SDK stack-leak reports

**Waiting on:** maintainer feedback, from either repo. No target date. We found the root cause of the ESO wedge above
(2026-10-06) and reported it twice:
[1Password/onepassword-sdk-go#288](https://github.com/1Password/onepassword-sdk-go/issues/288) (a comment with a repro
and the cause, plus a follow-up pointing at go-sdk) and
[extism/go-sdk#102](https://github.com/extism/go-sdk/issues/102) (the root fix). In short: when a request fails inside
Extism go-sdk's `http_request` host function (a network error, or a context deadline or cancellation), it calls
`panic(err)`, and the guest's wasm stack pointer is never restored. Each failure leaks ~51KiB of the core's 1MiB shadow
stack, so after 20 failures every call on that process-wide instance fails with `wasm error: out of bounds memory
access`, permanently. Not a heap leak: guest memory, Go heap and RSS stay flat, and our own ESO's memory stayed flat
through an 8-hour wedge. The `dyegoe` memory growth reported in #288 is unexplained. A four-line experiment (return an
empty response with status 0 instead of panicking) fixed it, including the deadline and cancellation path.

When either repo answers:
- **extism/go-sdk#102:** if the maintainers pick a direction, write the PR with a regression test. Surface the real
  error to the guest (the experiment discards it), and check what other PDKs do with a status-0 response. go-sdk's last
  commit and release were spring 2025, so don't expect a quick merge.
- **onepassword-sdk-go#288:** if they'd take it, propose treating a wasm trap as fatal for the instance (rebuild the
  plugin and re-init live clients from their saved configs). The `runtime.SetFinalizer` release of a client ID needs a
  generation counter, or a finalizer firing after a rebuild would release another client's ID. Weaker case now that the
  panic fix also covers deadlines; it's belt and braces for traps we haven't seen.
- **Either lands in a release:** then do what the ESO item above says (confirm the running ESO version has it, then
  remove `manifests/eso-restarter/` and the alert text), and delete this item.
- **Meanwhile:** `manifests/eso-restarter/` restarts ESO automatically on the wedge signature, and the daily check in
  [Watching](../watching/eso-1password-wedged-client.md) tells us when it fires. After the first real wedge, review how the detection and notices behaved and
  note the outcome in [Done](../done/README.md).
- **Fork decision:** due since 2026-12-01; now in Ready as
  [Decide whether to fork go-sdk and the 1Password SDK](../ready/decide-whether-to-fork-go-sdk-and-the-1password-sdk.md).
