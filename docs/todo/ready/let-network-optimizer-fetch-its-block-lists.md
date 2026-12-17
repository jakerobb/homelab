# Let Network Optimizer fetch its block lists

**Found 2026-12-16** by the daily upgrade checker. Network Optimizer's public block lists are empty, and have been since
the feature arrived. Every hourly refresh logs `Public block list spamhaus-drop not refreshed, keeping 0 entries: The
request was canceled due to the configured HttpClient.Timeout of 30 seconds elapsing` (25 in the 24 hours to
2026-12-17), and `cloudflare-ranges` fails the same way. The pod stays Running and healthy throughout, so nothing else
points at it.

The cause is our own egress policy, not the sources. Under the namespace's `default-deny`, the CiliumNetworkPolicy in
[`manifests/network-optimizer/networkpolicy.yaml`](../../../manifests/network-optimizer/networkpolicy.yaml) allows the
LAN and ICMP echo to the internet, but no TCP to the internet. `curl` from the pod times out for every outside host
(github.com, www.cloudflare.com, www.spamhaus.org), while the same Spamhaus URL returns 200 from rpi5-1. The policy's
header comment already anticipates this: "If a feature needing TCP to the internet ... stops working, add an
`internet()` rule here."

The lists fetch from (upstream `src/NetworkOptimizer.Threats/Blocking/`):

- `spamhaus-drop`: `https://www.spamhaus.org/drop/drop_v4.json` and `drop_v6.json` (`PublicBlockLists.cs`).
- `cloudflare-ranges`: `https://api.cloudflare.com/client/v4/ips` (`PublicBlockListCache.cs`).
- Not turned on here, but in the app's other profiles: ThreatFox (`threatfox-api.abuse.ch`), Q-Feeds
  (`api.qfeeds.com`), CINS Army (`cinsscore.com`), IPsum (`raw.githubusercontent.com`), blocklist.de
  (`lists.blocklist.de`), DShield (`feeds.dshield.org`), Feodo Tracker (`feodotracker.abuse.ch`) and Tor exits
  (`check.torproject.org`).

## Fix

Pick one:

1. **FQDN egress (narrowest).** Follow the Zigbee2MQTT pattern in
   [`manifests/zigbee2mqtt/networkpolicy.yaml`](../../../manifests/zigbee2mqtt/networkpolicy.yaml): add
   `rules.dns: [{matchPattern: '*'}]` to the existing kube-dns egress rule (toFQDNs only works when Cilium's DNS proxy
   sees the lookups), then add:
   ```yaml
       - toFQDNs:
           - matchName: www.spamhaus.org
           - matchName: api.cloudflare.com
         toPorts:
           - ports:
               - port: '443'
                 protocol: TCP
   ```
   Each list turned on later needs its host added here, or it fails silently the same way.
2. **The usual "internet minus RFC1918 on 443" rule.** Simpler, and covers every list and any future feature (update
   check, WAN test), at the cost of a wider policy for an app that already holds UniFi credentials.

Either way, update the policy's header comment and the "Known guesses" bullet in
[`argocd/README.md`](../../../argocd/README.md)'s NetworkPolicies section, which still says Network Optimizer only needs
ICMP out. If option 1, add it to that section's FQDN egress bullets too.

## Check

`kubectl -n network-optimizer logs deploy/network-optimizer -c network-optimizer --since=2h | grep "not refreshed"`
prints nothing after the next hourly refresh, and Network Optimizer's block list settings show non-zero entry counts
for Spamhaus DROP. `hubble observe -n network-optimizer --verdict DROPPED` shows no TCP 443 drops.
