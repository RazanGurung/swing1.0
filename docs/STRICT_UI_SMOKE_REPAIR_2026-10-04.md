# Strict UI smoke repair — October 4, 2026

**Historical record:** the strict UI stress harness and its obsolete helpers
were retired on October 5 at the operator's request after practical
verification. See [completion and cleanup](SMOKE_COMPLETION_2026-10-05.md).

The smoke harness resumed each subsequent synthetic action directly from a
resolved `requestAnimationFrame` promise. That continuation runs before the
browser finishes the rendering task, so another action's DOM/layout work can
join the preceding frame's work. The harness now dispatches the next input
from a separate browser task through `MessageChannel`, then starts its timer.
It retains the same two-frame measurement, sample counts, readiness deadlines,
latency limits and global 50 ms long-task gate. No baseline is subtracted and
no measured slow sample is discarded.

The report now retains mobile and exhaustive-control samples, action timestamps,
long-task/action/retained-chart-phase overlap, and profiler-shutdown timestamps.
An action checkpoint is written before the potentially lengthy hydration and
retention wait. Chart phase diagnostics include their start times; chart
algorithms, outputs and production scheduling are unchanged.

## Verification

- Timing and mutation-route regressions: 7 passed.
- Complete frontend suite: **176 files / 1,632 tests passed**, exit 0.
- Before correction, isolated UI with five-minute hydrated soak failed:
  Movers max **122.7 ms**, Trade max **116.3 ms**, warm symbol commit p95
  **63.6 ms**, **13 long tasks**, and cold 1m missed ten seconds. Hydration
  waited **396,507 ms**; retention passed (heap **+0.57%**, nodes **+0.65%**,
  listeners/documents flat).
- After correction, unprofiled short UI stress passed all frame/interaction
  limits with **zero long tasks**, **144/144** static controls, and no
  runtime/HTTP/integrity errors. Movers p95/max **36/43.6 ms**, Trade
  **30.7/44.9 ms**, warm symbol commit p95 **37.5 ms**. Cold 1m was its sole
  failure: it recovered automatically at **28,623 ms**, preserving the failed
  ten-second sample. This short run has no retention soak and is **not** a
  complete strict acceptance pass.
- A diagnostic profile also passed interaction limits, but reported two long
  tasks (60/52 ms) after its timeline had ended, during profiler shutdown.
  That timing correlation does not identify an application bottleneck; the
  profile run remains failed and diagnostic.

Historical evidence was generated under `performance-results/`:
`live-smoke-20261005T062026Z` (before), `live-smoke-20261005T063519Z`
(profile), and `live-smoke-20261005T063751Z` (after, short).

The complete unprofiled sequence `live-smoke-20261005T064302Z` finished at
00:02 PDT on October 5 in the previous `pez_HL291` workspace. Go race
(**633 tests / 21 packages**), readiness, health, chart (**341 checks**) and
scanner (**13 checks**) passed. UI exercised **144/144** static controls with
no runtime, console or HTTP errors. All measured readiness targets passed;
BTC 1m took **9,331.6 ms**. Movers p95/max was **36.7/42.5 ms**, Trade
**29.2/39.7 ms**, and warm symbol commit p95 **37.5 ms**.

The five-minute retention soak passed after **376,249 ms** of hydration and
**33/33** ready scanner markets: heap **+2.13%**, nodes **+1.06%**, and
listeners/documents flat across **5,782 actions**. Four tasks exceeded 50 ms
(**113/74/52/56 ms**); two occurred during the soak. That was the sole UI
failure. The sequence is complete and **failed**, with strict acceptance still
historically unmet. Its saved summary inconsistently reports `exitCode: 0`; the failed UI
gate and `status: failed` are the authoritative outcome. A local stub check of
the runner reproduced correct exit 1 and summary exit 1 for a failed gate.

The inherited evidence is not a smoke pass for the current workspace:
`pez_HL292` has a different backend hash and HTML files. A fresh isolated run
is recorded in [smoke completion](SMOKE_COMPLETION_2026-10-05.md). Raw
reports are disposable once their results have been recorded in Markdown.
