# Concurrency acceptance contract

The target is the isolated Linux/MySQL/Redis/prefork stack in `deploy/compose.bench.yml`.
No external models, production data or credentials are used. Direct API performance
is separate from the production Nginx IP limit (120 ordinary API requests/minute).

Declare the criteria before measuring:

- Healthy mixed workload: 20 primary requests/s for 60 s, deterministic 1:19
  detection-submission/list weighting, fixed 54,000-row generated dataset, 3 runs.
  Zero client capacity skips, 429, 5xx and uncertain writes; all accepted tasks
  succeed; HTTP p95 <= 300 ms / p99 <= 800 ms; queue-wait p95 <= 5 s and
  task end-to-end p95 <= 15 s. These are project acceptance goals, not prior results.
- Read workload: 50 list requests/s for 30 s, page size 20, 3 runs; same HTTP
  criteria. Do not describe this read rate as detection throughput.
- Overload: 30 SAMPLE submissions/s for 10 s; SAMPLE intentionally sleeps 1 s.
  Per-type unfinished count never exceeds 50, excess requests get 429 with
  Retry-After, reads remain available, no 5xx/unknown write, all accepted tasks
  finish after load stops and all admission reservations return to zero.
- Duplicate retries: 200 same-key submissions produce one logical task and one
  set of committed results; differing content receives 409.
- Same-name uploads retain different immutable files/digests and import the
  correct contents. Retry of one upload reuses its dataset and task.
- Kill the dedicated ingestion worker during a real large import. Automatic
  recovery completes within lease + 60 s, retry budget is finite, the final
  row count is exact and no partial import commits. Also verify stale ownership
  cannot commit with independent MySQL connections.
- Stop isolated Redis temporarily. HTTP admission remains durable; restart the
  broker and reconcile every accepted task. Recovery target: 90 s.
- Exporter observes committed worker states across processes; microsecond task
  clocks, image ID, actual container CPU/memory quotas, worker pool and connection
  high-water mark are recorded with the results.

No before/after speedup percentage is valid against the earlier Windows thread
baseline: the deployment, schema, queue topology and initial database differ.
