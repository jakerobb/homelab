# Go app manifests' image tag comments (2026-12-26)

**Done.** The comments in the `truenas-exporter`, `modbus-controller` and `restock-radar` deployments now describe the image tags
as they are: a UTC timestamp (`YYYYMMDDHHMMSS`), one per publish. They still described the older day-only tags.

`restock-radar`'s comment also justified its digest pin by saying that a second publish on the same day moves the tag. That can't
happen now, so it gives the reason that still holds: the digest is what guarantees which image runs.
