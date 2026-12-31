# Write latency follow-up: stable group buckets

## Method

Compare identical saved release binaries from the preceding paired benchmark
(baseline e9737b1 vs group-bucket candidate). Run ten AB/BA pairs and five
interleaved AA controls (both use the baseline binary); no concurrent trials.
Each trial creates a fresh persistent database on the workspace filesystem,
loads 100,000 deterministic shuffled rows in a single transaction, performs
300 durable single-key UPDATEs, closes/reopens, checks count and independently
calculated SUM, and checks every updated key. Both use the same seed in a pair.
Timing includes SQL parsing, IPC and durable publication. No fsync relaxation.

```sh
python benchmarks/paired_write_latency.py --before /path/to/baseline \
  --after /path/to/candidate --output write-retest.json --pairs 10 --controls 5
```

30/30 trials completed: 3,000,000 rows counted with independent aggregate
verification and 9,000 updated keys individually verified.

## Results (ms, lower is better)

| Metric | Baseline | Candidate | AA baseline A | AA baseline B |
| --- | ---: | ---: | ---: | ---: |
| Bulk load median | 270.499 | 334.991 | 427.414 | 233.240 |
| Insert portion median | 254.317 | 312.880 | 409.518 | 220.441 |
| Load COMMIT median | 21.243 | 23.195 | 23.728 | 11.518 |
| UPDATE p50, pooled | 8.141 | 7.197 | 7.779 | 8.101 |
| UPDATE p95, pooled | 21.656 | 20.601 | 22.989 | 20.500 |
| UPDATE p99, pooled | 38.350 | 43.914 | 54.315 | 53.687 |
| UPDATE maximum, pooled | 166.114 | 228.839 | 259.298 | 440.296 |
| Median per-trial UPDATE maximum | 56.757 | 56.386 | 128.091 | 80.523 |

Bulk load was 23.8% slower by ratio of medians, but only 7.8% slower by
median within-pair ratio; the candidate won four of ten pairs. Identical
baseline binaries varied substantially: B was 45.4% faster by ratio of
medians and faster in all five pairs. The candidate's p50 and p95 improved,
p99 and pooled maximum worsened, and median per-trial maximum was nearly
unchanged. The identical-binary peak differed by 69.8%.

The patch only changes SELECT aggregation group bookkeeping; no INSERT,
UPDATE, WAL or durability method was altered. The write workload does not
execute grouping inside measured intervals. The AA control indicates a
strong uncontrolled timing effect; these data do not isolate a causal
write regression or prove absence of one. Treat bulk throughput and tail
latency as unresolved until repeatable measurements on dedicated hardware.
No change to the database engine was made during this investigation.

Raw observations: [group-write-retest.json](group-write-retest.json).
