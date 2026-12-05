# HexOS NAS VM — PCIe passthrough of the T500 (2TB) and P3 Plus (4TB) NVMe
# drives, raw block access for its own ZFS pool rather than virtual disks.
#
# IOMMU group check (2026-09-13, live host): both drives sit alone in their
# own IOMMU group (P3 Plus = group 17, T500 = group 18) — clean isolation,
# no ACS override needed. See docs/hexos-install.md for how these PCI
# addresses were derived.
#
# PCI addresses are stable identifiers of the physical PCIe lanes the drives
# are wired to, not the drives themselves — if either NVMe is ever moved to a
# different M.2 slot on the board, these addresses (and this config) would
# need re-deriving.
#
# Passthrough goes through named PCI resource mappings, not raw PCI IDs
# directly on the VM's hostpci config — Proxmox hard-rejects raw hostpciN IDs
# for anything but root@pam ("only root can set 'hostpciN' config for
# non-mapped devices"), which breaks the api_token auth this repo uses on
# purpose (see providers.tf). Mappings sidestep that entirely.
locals {
  hexos_iso_file_name = "TrueNAS-SCALE-25.10.3-HexOS.iso"

  hexos_passthrough_drives = {
    p3plus = {
      id           = "c0a9:540a" # vendor:device, from lspci -nn (P3 Plus, 4TB)
      subsystem_id = "c0a9:5021" # from lspci -nn -vvv, "Subsystem:" line
      path         = "0000:08:00.0"
      iommu_group  = 17
    }
    t500 = {
      id           = "c0a9:5415" # vendor:device, from lspci -nn (T500, 2TB)
      subsystem_id = "c0a9:2b00" # from lspci -nn -vvv, "Subsystem:" line
      path         = "0000:09:00.0"
      iommu_group  = 18
    }
  }
}

resource "proxmox_hardware_mapping_pci" "hexos_drive" {
  for_each = local.hexos_passthrough_drives

  name = each.key
  map = [{
    id           = each.value.id
    subsystem_id = each.value.subsystem_id
    node         = var.proxmox_node_name
    path         = each.value.path
    iommu_group  = each.value.iommu_group
  }]
}

resource "proxmox_download_file" "hexos_iso" {
  node_name    = var.proxmox_node_name
  content_type = "iso"
  datastore_id = "local"
  file_name    = local.hexos_iso_file_name

  # HexOS is TrueNAS SCALE under the hood; this is the plain ISO Proxmox VMs
  # can boot directly, as opposed to the "HexOS Imager" tool on
  # downloads/install docs, which only writes to a physical USB drive (a
  # bare-metal-install workflow that doesn't apply to a VM guest).
  # No published checksum to pin yet (see images.tf's talos_worker_image for
  # the same open TODO on the Talos qcow2).
  url = "https://downloads.hexos.com/${local.hexos_iso_file_name}"
}

resource "proxmox_virtual_environment_vm" "hexos" {
  node_name = var.proxmox_node_name
  name      = "hexos"

  # Never let an apply silently power-cycle the NAS (added 2026-09-21, after
  # an apply auto-rebooted this VM to apply an ide3 change and it failed to
  # come back up on its own — see docs/hexos-install.md#terraform-reboot-gate
  # for the incident). false means: a change that *requires* taking the VM
  # offline now fails the apply instead of doing it automatically, and a
  # change that applies live but still wants a reboot just warns instead of
  # rebooting. Either way, restarting hexos becomes a deliberate, separate,
  # manual step — plan first, confirm what it wants to do, decide when.
  reboot_after_update = false

  machine = "q35" # required for PCIe passthrough (i440fx doesn't do it cleanly)
  bios    = "ovmf"

  efi_disk {
    datastore_id = "local-lvm"
    file_format  = "raw"
  }

  cpu {
    type  = "host"
    cores = 6
  }

  memory {
    # 32 GiB, up from 10 GiB (the host went from 32 GB to 64 GB on 2026-12-04).
    # The host only runs this VM and talos-worker-1 (24 GiB) until the NAS
    # moves to its own box, so the rest goes here: a bigger ZFS ARC, and SCST
    # (the iSCSI target) sizes its command-memory limits at 25% of RAM, so
    # about 8 GB total and 3.3 GB per device, against about 2.5 GB and 1 GB at
    # 10 GiB. The earlier bump from 8 GiB (2026-10-08) was for SCST failing to
    # allocate 8 MiB command buffers ("Allocation of sgv_pool_obj failed (size
    # 8388608)" in /var/log/scst.log), the cause of the Prometheus volume
    # stalls of 2026-09-29, 10-05 and 10-07. 32 + 24 leaves about 5.5 GiB of
    # the host's ~61.5 GiB usable (1 GiB goes to the iGPU) for Proxmox itself.
    dedicated = 32768
    # No `floating` set — ballooning disabled. ZFS wants to size its ARC
    # against a stable amount of RAM; Proxmox reclaiming memory out from
    # under it fights that.
  }

  scsi_hardware = "virtio-scsi-pci"

  # HexOS's own boot disk — NOT the storage pool. The T500/P3 Plus are passed
  # through raw below and must never be touched by the OS installer.
  disk {
    interface    = "scsi0"
    datastore_id = "local-lvm"
    size         = 32
    file_format  = "raw"
  }

  # No cdrom block — HexOS is installed and boots clean from scsi0. The
  # installer ISO stays downloaded (proxmox_download_file.hexos_iso above)
  # in case a reinstall is ever needed, just no longer attached to the VM.
  boot_order = ["scsi0"]

  hostpci {
    device  = "hostpci0"
    mapping = proxmox_hardware_mapping_pci.hexos_drive["p3plus"].name
    pcie    = true
  }

  hostpci {
    device  = "hostpci1"
    mapping = proxmox_hardware_mapping_pci.hexos_drive["t500"].name
    pcie    = true
  }

  network_device {
    bridge      = "vmbr0"
    model       = "virtio"
    mac_address = "02:00:00:00:00:33" # -> 192.168.102.33 (DHCP reservation, add on the UCG)
  }

  vga {
    # "std" (the default) corrupted irrecoverably partway through the HexOS/
    # TrueNAS installer's ncurses wizard once it changed resolution — a known
    # Cirrus/std-emulation weak spot with Linux guest console mode switches.
    # virtio-gpu handles that far more reliably.
    type = "virtio"
  }
}
