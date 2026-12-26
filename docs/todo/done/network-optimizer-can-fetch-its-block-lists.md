# Network Optimizer can fetch its block lists (2026-12-26)

**Done.** Network Optimizer's public block lists had been empty since the feature arrived. Our own egress policy blocked them: the
namespace allowed the LAN and ICMP to the internet, but no TCP. The pod stayed healthy, and the only sign was `not refreshed,
keeping 0 entries` in its log every hour.

[`manifests/network-optimizer/networkpolicy.yaml`](../../../manifests/network-optimizer/networkpolicy.yaml) now allows HTTPS to the
two hosts the enabled lists come from, `www.spamhaus.org` (Spamhaus DROP) and `api.cloudflare.com` (Cloudflare's address ranges),
using `toFQDNs` as Zigbee2MQTT does. Opening 443 to the whole internet would have been simpler, but this app holds UniFi
credentials.

The app's other lists are off. Turning one on means adding its host to the policy: ThreatFox (`threatfox-api.abuse.ch`), Q-Feeds
(`api.qfeeds.com`), CINS Army (`cinsscore.com`), IPsum (`raw.githubusercontent.com`), blocklist.de (`lists.blocklist.de`), DShield
(`feeds.dshield.org`), Feodo Tracker (`feodotracker.abuse.ch`) and Tor exits (`check.torproject.org`).

To check it, this should print nothing for the hours since the last deploy:

```bash
kubectl -n network-optimizer logs deploy/network-optimizer -c network-optimizer --since=2h | grep "not refreshed"
```
