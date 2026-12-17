# Correct the Go app manifests' image tag comments

The four Go apps' publish workflows tag each image with a UTC timestamp, `date -u +%Y%m%d%H%M%S`, so every publish
gets its own tag. [argocd/README.md](../../../argocd/README.md)'s restock-radar section and the
[`renovate.json`](../../../renovate.json) rule for `jakerobb/*` images both say so (`YYYYMMDDHHMMSS`), and the
deployed tags agree (`truenas-exporter:20261212225420`, `restock-radar:20261217145552`). Three manifest comments still
describe the older day-only tags:

- [`manifests/truenas-exporter/deployment.yaml`](../../../manifests/truenas-exporter/deployment.yaml#L7): "Image tags
  are YYYYMMDD dates from the repo's GHA publish workflow".
- [`manifests/modbus-controller/deployment.yaml`](../../../manifests/modbus-controller/deployment.yaml#L2): "Its
  publish workflow pushes a YYYYMMDD tag on every push to main".
- [`manifests/restock-radar/deployment.yaml`](../../../manifests/restock-radar/deployment.yaml#L42-L44): "Pinned by
  digest as well as tag: the app's date tags are UTC days, and a second publish on the same day moves the tag". This
  one gives a reason for the digest pin that no longer holds: a second publish gets a new tag.

## Fix

Describe the tag as a UTC timestamp, one per publish, in all three. For restock-radar, keep the digest pin but give
the reason that still applies (the pin is what makes the image immutable; see
[Pin container images by digest](pin-container-images-by-digest.md)), or drop the reason if that item covers it.

## Check

`grep -rnE "YYYYMMDD |UTC days" manifests/` finds nothing, and the three comments agree with argocd/README.md.
