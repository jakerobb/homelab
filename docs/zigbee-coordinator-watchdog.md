# Zigbee coordinator watchdog

A Home Assistant automation that notices when the Zigbee network goes quiet and
restarts Zigbee2MQTT to bring it back.

## Why

On 2026-12-09, around 20:02, the Zigbee coordinator (the network adapter at
`tcp://192.168.102.4:6638`) went deaf. No device messages came in, and every
command Zigbee2MQTT sent failed with:

```text
SREQ: AF - dataRequest ... failed with status '(0x02: INVALID_PARAM)'
```

The adapter still answered pings and its TCP port stayed open, so Zigbee2MQTT
logged no disconnect and looked healthy. The UI showed stale readings, and
scheduled on/off commands (the Christmas lights at 21:00 and 23:00) failed
silently. Restarting Zigbee2MQTT fixed it, because a restart sets the adapter
up again. After the restart the coordinator reported firmware revision
`20261209`, so a firmware update on the adapter that evening may have been the
cause.

## How it works

The watchdog has two parts, both in Home Assistant's own config on its PVC (not
in git; see
[the Home Assistant migration notes](todo/done/home-assistant-compose-workload-migration.md)):

- **`sensor.zigbee_messages_received`** (an MQTT sensor in `configuration.yaml`)
  reads Zigbee2MQTT's health report on `zigbee2mqtt/bridge/health`, which is
  published every 10 minutes. Its state is the total message count across all
  devices, and its `z2m_uptime_sec` attribute is Zigbee2MQTT's uptime. When the
  coordinator works, the total changes with every report (dozens of messages
  every 10 minutes).
- **The "Zigbee coordinator watchdog" automation** (`automations.yaml`, id
  `zigbee_coordinator_watchdog`) fires when the sensor hasn't changed for 25
  minutes, which means two reports in a row with no new messages. It then:
  1. sends a notification to the phone and a persistent notification (which is
     also forwarded to ntfy);
  2. publishes to `zigbee2mqtt/bridge/request/restart`, Zigbee2MQTT's own
     restart request (no Kubernetes access needed);
  3. waits up to 20 minutes for a health report with traffic, then notifies
     either that the network is back or that it's still down.

The automation restarts Zigbee2MQTT at most once every 2 hours. If the network
goes quiet again while Zigbee2MQTT's uptime is under 2 hours, the automation
only notifies, asking for a power cycle of the coordinator, so it can't loop
restarts. It also can't re-fire until the sensor changes again.

The time from failure to restart is 25 to 35 minutes, depending on where the
failure falls between health reports.

## If it fires

- **"Zigbee network back":** commands sent while it was down were lost, and Home
  Assistant doesn't retry missed schedules. Check anything that should have
  switched during the outage.
- **"Still down after a restart":** restarting Zigbee2MQTT wasn't enough.
  Power-cycle the coordinator, then restart Zigbee2MQTT:

  ```bash
  ssh jakerobb@rpi5-1.lan 'kubectl -n zigbee2mqtt rollout restart deploy/zigbee2mqtt'
  ```

## Changing it

Edit the files on the Home Assistant pod (`/config/configuration.yaml` for the
sensor, `/config/automations.yaml` or the automation editor for the
automation). The automation can be reloaded from the UI. A change to the MQTT
sensor needs **Developer tools → YAML → Manually configured MQTT entities**
or a restart.
