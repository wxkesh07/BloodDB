# Performance upgrade baseline review

Review binary SHA-256: 299c6812995fa7e8f9e4f810d98af58fbf512169e3e333a85f8831967475cc40
(previous stable-group-bucket candidate). No additional engine optimisation was
made in this review. Workloads use disposable local databases.

## WAL and disk I/O

8-client benchmark: 160 ungrouped commits vs 34 grouped (5 ms collection
window), 29 vs 0 serialization retries; elapsed 1.622 vs 1.726 s. Exact reopen
checks passed including the separate duplicate/valid test. Batching reduces
publications but is not universally faster. Both segment and manifest use
stable atomic publication. Do not remove either sync point without a new
durability protocol. Direct single-buffer redo framing is the next scoped
optimisation candidate, not yet implemented.

## Query engine

Current grouping patch stores stable dense group buckets but still materializes
matched rows and scans each group once per aggregate projection. Streaming
accumulators should remove those copies. The row-oriented tagged GCell layout
is not a contiguous integer column; a vectorized path must prove benefit and
preserve NULL and checked SUM behavior. Neither streaming nor vectorization has
been implemented in this review.

## Capacity and concurrency

General mode committed 1,000,000 rows in ten durable batches (2.931 s), created
a 27,033,640-byte checkpoint (0.396 s), reopened and counted (1.096 s), checked
every row and aggregate (3.045 s), and verified update and rollback.

Gateway group-commit scale review: 5 ms collection delay, explicitly configured
max_clients per trial, 20 disjoint autocommit INSERTs per client, one trial
per scale, synthetic small table, no retries, exact reopened rows.

| Clients | Acknowledged and verified | ops/s incl connect | p99 ms | Groups |
| ---: | ---: | ---: | ---: | ---: |
| 8 | 160 | 148.6 | 92.14 | 60 |
| 16 | 320 | 267.1 | 100.71 | 66 |
| 32 | 640 | 169.2 | 300.72 | 42 |
| 64 | 1,280 | 240.7 | 417.24 | 45 |

All 2,400 acknowledged rows verified exactly. Latency rises at 32 and 64,
and throughput is non-monotonic; do not extrapolate from these single runs.
This does not validate a million-row database under 64 clients, mixed conflicts
at scale, WAN, or 10M general rows. The default gateway cap remains 32.
No physical power-loss, production migration, or security certification.

Raw data: [scale](concurrent-scale-review.json), [capacity](general-million-review.json),
[group commit](group-commit-review.json). Reproduce scale with
`PYTHONPATH=/path/to/deps python tests/concurrent_scale_review.py build/blooddb /tmp/scale.json`.
