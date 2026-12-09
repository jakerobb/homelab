# nut-exporter: NUT relay and web UI (Compose workload migration)

**Done (2026-09-29).** `nut-influx-relay` and `nut-webui` were replaced rather than moved. The relay itself was renamed
nut-relay and gained a Prometheus output alongside its InfluxDB one; in that mode it now runs in the cluster and reads
both UPSes: the rack UPS from `nut-upsd`, which stays on rpi5-1 because the UPS is on its USB, and the UniFi UPS Tower
directly. DRuggeri/nut_exporter was tried first and can't read the Tower (its NUT client chokes on the Tower's `ERR`
replies). SigNoz federates `{job="nut-exporter"}`, and the Power dashboard has a section per UPS. New ntfy alerts cover
on-battery, low battery, overload and a UPS going quiet. The InfluxDB history was not migrated. Details:
[`../../../argocd/README.md`](../../../argocd/README.md#nut-exporter-replaced-composes-nut-relay-and-web-ui-2026-09-29).
