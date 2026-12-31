# Restart Zigbee2MQTT when the coordinator's firmware changes

**Priority:** high

The Zigbee coordinator (SLZB-06p10U, `192.168.102.4`) updates its Zigbee radio firmware by itself, and seems to lose its
network settings each time. Zigbee is then down until Zigbee2MQTT restarts and restores them from its backup. Today the
[watchdog](../../zigbee-coordinator-watchdog.md) does that restart, but only after 25 to 35 minutes of silence, and commands
sent in the meantime are lost. Restarting as soon as the firmware version changes would cut that to a few minutes.

**What we know (2026-12-25):**
- Zigbee2MQTT's log shows `Cannot backup - adapter not commissioned`, then `zigbee-herdsman started (restored)`, on
  2026-12-09, 12-15 and 12-23. On 12-15 and 12-23 the firmware was newer than on the previous start (`20261212`, then
  `20261222`); on 12-09 it was `20261209`. Restarts with no firmware change in between log `(resumed)` and need no restore.
- We chose to leave automatic updates on. The SMLIGHT integration has an "Auto Zigbee update" switch
  (`switch.slzb_06p10u_auto_zigbee_update`, disabled in Home Assistant by default) if that changes.
- `update.slzb_06p10u_zigbee_firmware` is too slow to use as the trigger: it showed the 12-23 update 12 hours later.
- `http://192.168.102.4/ha_info` reports the version as `Info.zb_version`, needs no login, and is reachable from the Home
  Assistant pod.

## Fix

These are edits to Home Assistant's own config on its PVC (not in git). They're a draft and haven't been run.

1. Create a text helper, `input_text.zigbee_radio_firmware_seen`. It remembers the last version across the adapter's reboot
   and Home Assistant restarts, when the sensor is briefly unavailable.
2. Add a sensor to `/config/configuration.yaml`, then restart Home Assistant:

   ```yaml
   rest:
     - resource: http://192.168.102.4/ha_info
       scan_interval: 60
       sensor:
         - name: Zigbee radio firmware
           unique_id: zigbee_radio_firmware
           value_template: "{{ value_json.Info.zb_version }}"
   ```

3. Add the automation:

   ```yaml
   - id: zigbee_firmware_changed
     alias: Restart Zigbee2MQTT after a coordinator firmware update
     mode: single
     triggers:
       - trigger: state
         entity_id: sensor.zigbee_radio_firmware
     conditions:
       - "{{ states('sensor.zigbee_radio_firmware') | int(0) > 0 }}"
       - "{{ states('sensor.zigbee_radio_firmware') != states('input_text.zigbee_radio_firmware_seen') }}"
     actions:
       - variables:
           old: "{{ states('input_text.zigbee_radio_firmware_seen') }}"
           new: "{{ states('sensor.zigbee_radio_firmware') }}"
       - action: input_text.set_value
         target:
           entity_id: input_text.zigbee_radio_firmware_seen
         data:
           value: "{{ new }}"
       # The first run only records the version.
       - condition: template
         value_template: "{{ old | int(0) > 0 }}"
       # Let the adapter finish starting.
       - delay: "00:01:00"
       - action: mqtt.publish
         data:
           topic: zigbee2mqtt/bridge/request/restart
           payload: ""
       - action: persistent_notification.create
         data:
           title: Zigbee coordinator firmware updated
           message: "{{ old }} to {{ new }}. Restarted Zigbee2MQTT."
   ```

Keep the watchdog as the backstop. It won't restart Zigbee2MQTT again within 2 hours of this automation doing so, only notify.
Merge [the longer liveness probe](https://github.com/jakerobb/homelab/pull/1418) first, so Kubernetes doesn't kill the
restart partway through.

## Check

- Set the helper to an older number, such as `20261212`, and run the automation's trigger by reloading the REST sensor. One
  restart should follow, and Zigbee2MQTT should log `Zigbee2MQTT started!`.
- After the next real firmware update, Zigbee2MQTT's log should show `started (restored)` within about 5 minutes of the new
  version appearing, with no watchdog notification.
- Describe the automation in [`../../zigbee-coordinator-watchdog.md`](../../zigbee-coordinator-watchdog.md).
