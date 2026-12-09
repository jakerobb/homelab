# rpi5-1 host firewall: enforcing

**Done (2026-11-04).** After the 2026-11-01 rule update ([`../../rpi5-1-firewall.md`](../../rpi5-1-firewall.md)), three days of
log-only output showed only broadcast UDP (UniFi discovery on 10001, TP-Link/Kasa on 9999 and 20002/20004, NetBIOS 138, SSDP, DHCP), which a
reject can't answer anyway. No unicast hits, and Proxmox's nightly backups were clean. `sudo ./install.sh enforce` was run on rpi5-1;
SSH, the API, all nodes and `nut-exporter` were fine afterward.
