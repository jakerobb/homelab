# Proxmox host config backup

**Done — deployed and running since 2026-09-11.** Daily cron on the Proxmox host itself tars up `/etc/pve`, network
config, apt sources, and chrony config, and ships it to rpi5-1 over a restricted SSH key (file transfer only, no
shell). See [`../../proxmox-config-backup.md`](../../proxmox-config-backup.md).
