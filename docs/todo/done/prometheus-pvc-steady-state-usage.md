# Prometheus PVC steady-state usage

**Done (2026-10-05).** The PVC was expanded from 10Gi to 20Gi on 2026-09-30 after hitting about 85% while still growing
about 0.4 GB per 12 hours. Once the 10-day retention window filled, growth flattened: 9.1 GB on 09-30, 10.1 GB on 10-03
and 10.4 GB on 10-05 (about 48% of 20Gi, about 250k head series). That headroom is enough, so no `retentionSize` or
cardinality cut was needed.
