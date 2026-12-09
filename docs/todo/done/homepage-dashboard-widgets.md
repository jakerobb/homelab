# Homepage dashboard widgets

**Done (2026-09-18).** Weather (Open-Meteo), Proxmox host CPU/mem, HexOS/TrueNAS disk usage, and UniFi Controller
(top-bar uptime/WAN/LAN/WLAN status) are all wired in and confirmed working (`argocd/apps/homepage/configmap.yaml` +
`deployment.yaml`), secrets encrypted
(`argocd/secrets/{proxmox-api-token,truenas-api-key,unifi-credentials}.homepage.sops.yaml`). Confirmed hosts:
`https://proxmox.lan:8006` (node name still the terraform *default*, `proxmox_node_name` — unconfirmed),
`http://truenas.lan` for the widget's own API calls vs. `https://local.hexos.com/dash` for the tile's click-through link
(two different things — see the comment in configmap.yaml). Remember to `sops -d ... | kubectl apply -f -` each once
pushed (no KSOPS yet, applied out-of-band like every other secret here).

The rpi5-1 CPU/mem widget (Glances) was deliberately deferred rather than shipped with the rest of this.
