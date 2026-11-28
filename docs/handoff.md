# Sequential implementation handoff

P01 local gate passed: 11/11 unit/integration controls plus pinned lint and format.
The original playbook was copied byte for byte from the supplied
Markdown. `main` tracks `origin/main` at the owner's selected GitHub repository.

Local environment: Python 3.12.3; Node 18.19.1; pytest 8.3.4; Ruff 0.9.10.
GitHub account authenticated. Repository-local author uses the account's GitHub
noreply address. No Cloudflare credential variable names were present.

Namespace runners fail with `Failed RTM_NEWADDR: Operation not permitted` and
`setting up uid map: Permission denied`. Landlock ABI 4 is available; P01 uses
Landlock filesystem restrictions plus seccomp network denial. P04 still needs a
protected container-capable control runner.

External prerequisites: Cloudflare Free account and scoped token, current budget
receipt, GitHub App and separate protected-runner identity, authorized demo repo,
official unlabeled Trap Pack inputs and independent evaluator. Do not manufacture
live receipts. Skip unavailable live checks and continue independent local work.

Stage commit/push receipts are kept in `.local/stage-receipts.jsonl`, outside the
tracked tree, and can be reconstructed from Git history plus `git ls-remote`.

P01 pilot: `traces/41c72d6a-cd82-48d6-95b2-32df13734d2a/pilot.json`.
The existing create cohort passes 2/2 before and 2/2 after; the newly supplied update
test passes 0/1 on the defective fixture and 1/1 on the candidate (+100 percentage
points). This measures fixture behavior, not the agent's accuracy or real models.
The candidate regression suite passes 3/3. Both model roles and embeddings used
explicit protocol doubles. Live preflight is BLOCKED by the four configuration
variables named in `.env.example`; actual Neurons and cash remain unmeasured.
Timeout/malformed/budget paths intentionally yield partial results and exit 2.

P02 next: TypeScript authenticated intake, immutable snapshots, SQLite-compatible
schema, and an evaluator-only contract registry. No public writer is enabled.

P02 implementation: `src/worker.ts:intake` verifies raw-byte HMAC with WebCrypto,
validates installation/repository/PR and persists immutable intake plus outbox in
one database batch. SQLite-backed Worker tests exercise five intake variants,
duplicates and same-SHA A/B/A requirement history. `snapshot.freeze` reconstructs
local Git objects by full SHA, preserving clauses and recording coverage gaps.
Remote GitHub hydration and cloud D1 execution are not live-tested.

`tests/contracts/manifest.json` registers 48 public groups with development variant
slots, checkpoint ownership, public assertions and observation mode. Future input
refs remain planned until their owning stage materializes them; no future group
has a passing score. Official keys and item labels were not supplied or read.
The case command runs T18/T19 development controls; unsupported stages/cases exit
blocked. This registry is a public-contract scaffold, not 48 executed groups.

P02 local check result: 28/28 Python checks and 7/7 Worker checks passed, plus
TypeScript typechecking, Ruff lint and formatting. Trace: `traces/p02-local/check.json`.
Future stage inputs and live effects remain explicitly planned/unmeasured.

P03 local gate: 49 Python checks plus 7 Worker checks. Durable FIFO leases,
bounded retries, per-run/day reservations, unknown-charge retention, outbox redrive,
append-only chained events and stop epochs are exercised with real SQLite clients.
External tool replies in state tests are explicitly controlled development inputs.
No cloud D1 concurrency, provider charge or live write is claimed.

Audit replay exposed an integer/REAL timestamp mismatch. Source normalization
improved the frozen old Python cohort from 43/46 to 46/46 strict passes and a fresh
cohort from 2/3 to 3/3. See `traces/p03-repair/metrics-comparison.md`; both cohorts
and the baseline reconstruction patch are preserved. The three fresh cases remain
regressions. State event exports are in `traces/p03-local/`.

## P04 local development handoff

`make check STAGE=P04`, `make case CASE=T15 MODE=dev`, and
`make case CASE=T25 MODE=dev` exercise the local evidence path. The P04 stage
check writes signed development receipts and subprocess logs under
`.local/p04-*/`. The controller compares the same test on separately staged
head and candidate fixtures, rereads the stored budget, and verifies the
receipts before returning a result. Development receipts carry no publication
permission. The signing key is generated in the controller for each local
comparison and retained in memory for that comparison.

The local substitution uses Linux Landlock and seccomp subprocesses with
read-only staged files, a writable scratch directory, and bounded execution.
The state suite uses local SQLite. The protected Docker runner and independent
production CI workflow remain unverified. `make runner-preflight` checks
Docker readiness separately. The previous Docker blocker is recorded under
`traces/p04-blocked/`.

**BLOCKED-deferred-to-P12** applies to live Cloudflare acceptance from this
workspace. P06 owns Cloudflare configuration. The owner verified the account
and smoke-tested the configured Workers AI models externally on 2026-11-28:

- `@cf/ibm-granite/granite-4.0-h-micro` used approximately 0.002 neurons per token.
- `@cf/qwen/qwen2.5-coder-32b-instruct` used approximately 0.06 neurons per token.
- `@cf/baai/bge-m3` returned 1024-dimensional embeddings.

These measurements come from the owner. Credentials stay in the owner's
environment.
