# P03 audit timestamp repair

SQLite REAL affinity changed integer timestamps from JSON `2000` to `2000.0`.
Normalize to float before hashing; replay now uses the same representation.

| Cohort | Before | After | Change | Improved / tied / regressed |
|---|---:|---:|---:|---|
| Frozen existing Python suite | 43/46 (93.48%) | 46/46 (100%) | +6.52 pp | 3 / 43 / 0 |
| Fresh clock cases | 2/3 (66.67%) | 3/3 (100%) | +33.33 pp | 1 / 2 / 0 |

Three old cases passed their test bodies but failed audit export at teardown;
those are strict case failures, not successes. The Worker cohort is outside this
paired denominator; its seven controls passed the candidate's full stage gate.
No model-quality or live-cost claims follow from these local measurements.

Baseline state source: `2ed4b58ee38aa3e7bfd6dfe4ee37c80ec45fb4c7a3be6a4da8c3d0d67e7878e5`.
Candidate state source: `09d17d58a4432b43b5c3932a0962955dc5f6df7174530bcb973fec2358e17cc5`.
The existing suite passed before the fresh manifest was created. Both builds used
identical fresh inputs, expectations, SQLite and scorer. See existing-before.json,
existing-after.json, fresh-before.json, fresh-after.json and existing-manifest.json.

To reproduce the baseline on a separate clean checkout of this stage, apply
`restore-baseline.patch`, then run the three original test modules (preflight,
snapshot and state). Run `PYTHONPATH=src .venv/bin/python tools/run_clock_cohort.py`
for the fresh cohort. Leave the main checkout at the fixed version.

Owner follow-up: no unresolved local clock cases. Remote D1 and real provider
behavior are unmeasured and require the later integration stages.
