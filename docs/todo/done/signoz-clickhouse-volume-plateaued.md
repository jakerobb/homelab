# SigNoz ClickHouse volume plateaued (2026-11-11)

**Done (no change needed).** `data-volumeclaim-template-chi-signoz-clickhouse-cluster-0-0-0` is at 21G of 30G (71%) on 2026-11-11,
down from 22G (74%) on 2026-11-04, so the 30-day TTL window has finished filling and the volume is flat. No resize or retention
change needed.
