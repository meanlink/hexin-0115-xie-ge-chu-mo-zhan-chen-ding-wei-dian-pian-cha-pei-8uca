# Persistent state

SQLite uses WAL and foreign keys. Each successful write command writes one runtime event inside the same transaction as its domain changes. Read commands run in a read-only transaction on a thread-local pooled connection and write no events, which keeps the online recommendation path under the latency budget. The audit process appends a deterministic digest to its ordered event chain without storing request bodies.

The read pool opens each pooled connection with `query_only` and begins a fresh read transaction per request; committing it only releases the read snapshot (no fsync), so the next request always observes the latest committed writes.

The storage process creates a consistent SQLite backup and checks its integrity before atomically replacing `latest.snapshot`. Copy it outside the active volume before removing the volume. Restore to a separate database while the service is stopped, open the copy and run `PRAGMA integrity_check` before switching the configured path.

Schema initialization applies the root domain schema once. Ordered migration files are named by their intended application order and are applied under a write lock.
