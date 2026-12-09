# Home Assistant pointed at in-cluster addresses

**Done (2026-10-08).** Home Assistant's MQTT, Z-Wave JS and Matter integrations now use the in-cluster Service names
instead of the LAN VIP hostnames. MQTT and Z-Wave were changed in the UI. The Matter integration has no reconfigure option,
so its URL was edited in `.storage/core.config_entries` on the `homeassistant-config` PVC with Home Assistant scaled to 0
(ArgoCD auto-sync paused on `root` and `homeassistant`, restored afterwards), through a throwaway busybox pod; the original is
kept as `core.config_entries.pre-matter-svc` there. The thermostat, Z-Wave and Zigbee devices all work. The VIPs themselves
come off in two days, see [Future](../future/README.md).
