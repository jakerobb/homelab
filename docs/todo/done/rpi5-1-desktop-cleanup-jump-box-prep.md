# rpi5-1 desktop cleanup (jump box prep)

**Done (2026-09-27).** First host-cleanup step toward rpi5-1's future as a jump box-only 4GB Pi (see
[Hardware](../hardware/README.md)). Purged the desktop extras: CUPS/hplip/sane and the printer drivers, wayvnc, RealVNC and
rpi-connect (GUI access is through the hardware KVM now), gvfs, pipewire/wireplumber/pulseaudio, xdg-desktop-portal,
rtkit, ModemManager and squeekboard, then ran `apt autoremove --purge`. That also removed the old 6.12.87 kernel; the Pi
runs 6.12.109, with 6.12.93 kept as a fallback. The minimal desktop stays (labwc, pcmanfm, wf-panel-pi, lightdm).
Bluetooth and avahi stayed until the 2026-10-06 jump box swap, then went too. The default target is now
`multi-user.target`, which frees roughly 550MB. For the GUI, run `sudo systemctl start lightdm`. tty1 autologins as
`jakerobb` (`getty@tty1.service.d/autologin.conf`), so the KVM console goes straight to a shell with passwordless sudo.
