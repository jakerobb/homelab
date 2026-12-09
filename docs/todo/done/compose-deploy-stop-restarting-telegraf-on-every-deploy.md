# Compose deploy: stop restarting Telegraf on every deploy

**Done (2026-09-27).** The deploy script restarts services whose bind-mounted config changed, and Telegraf's `/:/hostfs`
mount contains every path, so any deploy that touched `docker-compose/` restarted it. The script now only considers
bind mounts under `~/docker` ([`../../../scripts/compose-deploy/compose-deploy.py`](../../../scripts/compose-deploy/compose-deploy.py)).
Tested against the live Compose config: Telegraf now matches only its own `telegraf.conf`.
