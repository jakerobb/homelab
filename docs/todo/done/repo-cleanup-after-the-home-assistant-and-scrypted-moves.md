# Repo cleanup after the Home Assistant and Scrypted moves

**Done (2026-10-08).** Deleted `docker-compose/homeassistant/` (config, blueprints, the two SOPS-encrypted files and the
public Lutron certs), the `homeassistant/*` entries in `DECRYPTED` and `VALIDATORS` in
`scripts/compose-deploy/compose-deploy.py`, the `.gitignore` lines for Home Assistant and Scrypted, and the Home Assistant
mentions in `docker-compose/README.md` and `docs/compose-deploy.md`. The Lutron key and the NUT password now live only in the
in-cluster config, covered by the nightly `homeassistant-backup`. Two items from the original list needed no work: a failed
`homeassistant-backup` or `scrypted-backup` Job is already caught by kube-prometheus-stack's default `KubeJobFailed`
alert (default rules are on, only `kubeProxy` is off), and Bluetooth and avahi on rpi5-1 were removed in the 2026-10-06 jump
box swap. Repointing Home Assistant at in-cluster addresses is the next entry.
