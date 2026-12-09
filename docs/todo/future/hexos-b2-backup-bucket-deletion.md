# HexOS B2 backup bucket deletion

**Waiting on:** local *redundant* storage for that data. The HexOS pool (`data`) is a single 4TB SSD (the P3 Plus) with the 2TB T500 as a
separate ZFS log device, so there is no redundancy: the B2 bucket is currently the only second copy of the restored P3
Plus data, and losing that one SSD would otherwise lose it. The restore itself is done and `rclone check`-verified (0 differences, 318821 files) as of 2026-09-20. Elapsed
time doesn't change this: a month of the pool staying healthy (reached 2026-10-20) doesn't make a single-disk pool safe.
**Delete the bucket only once the data also lives on redundant local storage** (for example, the replacement NAS
hardware with a mirrored or RAID-Z layout), and re-run `rclone check` against the new copy first. No target date.
