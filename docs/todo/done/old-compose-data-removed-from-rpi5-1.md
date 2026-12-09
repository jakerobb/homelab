# Old Compose data removed from rpi5-1

**Done (2026-10-08).** One week after the 2026-10-01 cutovers, the in-cluster Z-Wave JS UI, Zigbee2MQTT, matter-server,
Home Assistant and Scrypted were all Running with 0 restarts, and the nightly `homeassistant-backup` and
`scrypted-backup` Jobs had completed. Deleted `~/docker/{zwave-js-ui,zigbee2mqtt,matter-server,homeassistant,scrypted}`
on rpi5-1 (`sudo rm -rf`), which also removed the plaintext Z-Wave and Zigbee keys, the Matter fabric keys, the HomeKit
pairing identities and `core.config_entries.pre-matter-url`. The in-cluster PVCs are now the only copies. The repo-side
cleanup is in the next entry.
