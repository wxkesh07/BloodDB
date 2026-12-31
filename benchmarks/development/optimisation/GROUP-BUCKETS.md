# Stable group buckets

Baseline: e9737b13ab56eaef2ac283336c6e2735d7117b55.
Change: map group keys to dense bucket positions instead of removing and reinserting hash entries for each matched row. Unordered results remain unordered; explicit ORDER BY is unaffected.

Reproduce with the existing paired harness on identical release configurations:
```sh
python benchmarks/paired_optimisation.py --before /path/to/baseline --after /path/to/candidate --repeat 3 --output paired.json
```

100,000 rows, 3 interleaved trials per binary; median JOIN + GROUP BY:
83.881 ms baseline, 54.271 ms candidate (35.3% lower latency).
All six trials verified 99,900 reopened rows each (599,400 total).
Two additional warm-query paired trials (nine timings per binary each) showed
12.9% and 18.1% lower median latency.

Native tests: 32/32; general SQL integration: 2,000 differential statements,
80 concurrent commits, 100,000 exact reopened rows, 6 interruption attempts,
4 corruption cases; legacy SQL/persistence integration passed.

Bulk load median increased 10.5% and maximum autocommit latency increased 46.5%
in this short paired run; these paths were not changed by the patch.
Host timing variability means broader performance regression checks remain
necessary. This is not a full production certification or power-loss test.

Raw data: [paired trials](group-buckets-paired.json).

Follow-up: [write latency retest](GROUP-WRITE-RETEST.md) includes ten AB/BA pairs and five identical-binary controls.
