# Cilium `upgradeCompatibility` flag removed

**Done (2026-10-16), synced 2026-10-17.** The `upgradeCompatibility: "1.19"` key,
set as a one-time flag during the 1.19→1.20 upgrade (2026-09-15), was removed from
[`../../../talos/cilium/values.yaml`](../../../talos/cilium/values.yaml) after Cilium 1.20.2 ran from 2026-09-16 with zero restarts on any
agent, envoy or operator pod (checked 2026-10-15). Its one effect was keeping `envoy-xds-mode` unset (the agent's legacy-safe
default) instead of 1.20+'s `"ads"`. The manual sync was done the evening of 2026-10-17 (about 22:40 local, after the
`ArgoManualAppOutOfSync` alert fired as its first live test). `cilium-config` now has `envoy-xds-mode: ads`, all 7 agents and 7
envoys were recreated and are Ready, and over the next two hours none restarted and neither the agents nor the envoys logged
an error or an xDS NACK. Not checked: L7/Ingress traffic by hand. Background:
[`../../../talos/README.md`](../../../talos/README.md#cilium-version-management).
