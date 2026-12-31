# Security areas the 2026-10-04 review didn't cover

**Priority:** medium

A read-only review of the repo, the cluster and rpi5-1 on 2026-10-04 found a solid baseline (Authelia default-deny with
two-factor, pinned image tags, key-only SSH, protected `main`) and some gaps, which have their own items. These areas
weren't reviewed, and still need a separate look:

- UniFi's inter-VLAN firewall and any WAN port forwards
- What Cloudflare exposes to the internet
- Proxmox and TrueNAS/HexOS API exposure
- 2FA on the GitHub, 1Password, Cloudflare and UniFi accounts
