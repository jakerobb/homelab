# `zigbee2mqtt-data` growth explained (2026-11-09)

**Done (no change needed).** The 2026-10-18 audit projected the 1Gi volume full in about 45 days. It uses 182MB of 973MB, and nearly
all of that is `log/`: Zigbee2MQTT starts a new log directory (up to about 26MB) at each restart and keeps 10, so it levels off near
260MB and the oldest directory has already been pruned. The straight-line projection was wrong. To make it quieter, lower
`advanced.log_level` or `log_directories_to_keep`.
