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

## P05 local draft

P04 was pushed to `origin/main` and verified at
`06cac8f7ccd276a4a96be42d4af0920ea96acf70`. P05's formatting classifier
reads frozen Git blobs and uses the pinned Ruff version with isolated
configuration. It checks syntax and comment anchors and returns the exact
candidate bytes. The local validator independently recomputes that delta
and rejects empty, altered, or mixed payloads.

The publishing checkpoint is open. The classifier alone issues no permit.
A fresh protected-runner preflight was blocked by the missing Docker
executable, immutable runner image, and controller receipt key. The
workspace also lacks the scoped GitHub App installation configuration. P04's local
receipts carry no publication permission. P05 still needs full validator replay,
a single-use permit, and verified writer and reconciliation checks before
the playbook can advance to P06.

### Control workflow and secret placement

The control repository is `liyancen0305/pr-review-control`. Its protected
runner bootstrap passed on GitHub Actions at
`205965625a92d8f484f7aeeb73e4909a43de9440`, run `46193759212`. This
fixed-fixture smoke workflow returns environment evidence. Its signed manual
run uses the scope `protected_runner_smoke` and issues no publication receipt.

| Repository | GitHub environment | Secret |
| --- | --- | --- |
| `liyancen0305/pr-review-control` | `pr-review-controller` | `RUNNER_RECEIPT_KEY` |
| `liyancen0305/pr-review-agent` | `pr-review-writer` | `APP_PRIVATE_KEY`, `RUNNER_RECEIPT_KEY` |

Both environments allow `main` only. The runner and writer receipt key
values must match and are encoded as 64 hex characters. The App key is the
complete PEM. The App ID is `5970977` and installation ID is `186949726`.
The existing installation target is the agent repository.

The local replay validates the audit hash chain, exact Ruff delta, current
lease and stop epochs, and matching signed sandbox receipt. The durable
single-use permit and live writer reconciliation still need implementation.

The owner configured the three environment secret entries. The writer uses
`APP_PRIVATE_KEY` because GitHub reserves the `GITHUB_` prefix for its own
secrets. GitHub lists all three expected entries without exposing their
values. The branch rule was initially unenforced while the repository was private.

The owner made the control repository public. GitHub now reports
`protected: true` for `main`, with one required approval, stale approval
dismissal, administrator enforcement, and force pushes and deletions disabled.
Control PR #1 adds the secret-name correction and runs the smoke fixture on
pull requests without controller credentials. GitHub requires approval from another account. The approving account,
`liyancen-approver`, is the project owner's second account. Full PR-bound runner evidence remains pending.

P05's local SQLite permit persists the action key, version, run, head,
lease and stop epochs, payload and audit prefix. Claiming it records an
unresolved intent and enters RECONCILING in one transaction. The local
receipt recorder checks the observed parent and candidate tree and
deduplicates repeated observations. The remote writer and a verified App
write remain pending.

Control PR #1 merged at `0825e10451f5e49af4e848759ce11103e4fe084a`.
Control PR #2 adds a main-only signing workflow. It independently derives the
exact Ruff candidate tree for the supplied PR head and signs a separate
static-evidence receipt. Agent PR #1 is a formatting-only fixture on dedicated
branches. The main-only signed run requires the control PR to be approved and
merged. Application test receipts and a verified App write remain separate
publication requirements.

Control PR #2 merged at `eb5c86ce412c8e6591bfa6220e605e58dae1f756`.
Protected-main run `46198491918` signed the static receipt for agent PR #1.
The downloaded receipt matched the independently read PR head, base,
requirement digest, format payload and candidate tree
`3bef43c4b8fcd62e1ae59ee90b105c5327b111b9`. The writer-side HMAC check
with the deployed secret remains pending. Local fixture behavior checks
passed three cases on each tree in the isolated subprocess. The required
protected application-test receipt and verified App write with
reconciliation remain open.

Control PR #3 merged at `b656c3dad08ae08414d67a786fe1fa2d85da76df`.
Protected-main run `46199073522` signed the fixture application evidence.
All three cases passed on both exact trees. Independent checks matched the
test definition digest, tested source digests, tree IDs, expected values and
observed values against the Git objects and the trusted test definition.
Writer-side HMAC verification and the App write with reconciliation remain
the open P05 publishing checkpoint.

The P05 fixture writer verified the controller HMAC using the writer
environment secret and authenticated as the scoped GitHub App. Run
`46199299072` made one conditional format commit and reconciled it by reading
its GitHub parent, tree, and author. Run `46199334076` found the same commit
on a second dispatch and made no write. The resulting signed App commit is
`956be071c06741a6da760f0b828606bf54c19406`. The bootstrap workflow is manual
and fixed to the fixture PR and file. General webhook-driven deployment and
live Stop integration are later stages. The P05 stage check independently
reads the commit and both run logs from GitHub.

## P06 local deployment and Stop handoff

The Worker serves signed webhook intake, a public homepage, and allowlisted
read-only version pages. Worker Stop and Resume share the coordinator's
durable control epoch. Stop revokes queued intake and unsent requests,
records cancellation intents, and preserves unresolved writes. Resume
admits fresh work without reviving revoked work.

Local Wrangler applied migrations 0001–0004 and served a signed webhook,
public run view, denied anonymous Stop, and authenticated Stop and Resume
against its D1 and Queue bindings. Its local config omits Workers AI to
avoid Wrangler's remote AI proxy. The deployment bundle includes the AI
binding and the exact owner-verified model IDs. A clean candidate tree
passed setup and the keyless demo, which emitted a real temporary Git
commit and local traces.

T28 observed actual local process termination. T48 used a controlled
writer response and verified replay suppression, stale-permit rejection,
and reconciliation against the original run. Live Cloudflare resources,
the hosted queue consumer, remote cancellation, and the live Stop race
remain BLOCKED-deferred-to-P12. README.md documents the operator-owned
deployment settings and the existing GitHub App format receipt.

## P07 frozen evidence retrieval

The retriever builds passages only from the hash-verified snapshot and
allowed regular blobs. It supports bounded code, head-side diff and
explicitly linked requirement reads, plus version-matched CI receipts.
Keyword and cosine searches start independently and fuse their top eight
ranks. The initial delivery is capped at two passages of up to 80 lines
each. A missing named definition can trigger a separate focused read.
Denied paths never enter the embedding packet, and a failed search is
recorded as a gap.

The fixed development index revision is `p07-lines-80-v1`, with a cosine
threshold of 0.70. On one controlled labeled query, keyword Recall@2 was
0/1 and fused Recall@2 was 1/1. The separate synthetic holdout exercises
the frozen threshold. Completion order, coverage gaps, and selected span
IDs are recorded under `.local/p07-retrieval/`. These are controlled-vector
checks. No provider-backed accuracy, official holdout score, or measured
Neurons are claimed. Live embedding acceptance remains deferred to P12.

## P08 lightweight routing

The local route separates its versioned instructions from PR and source
evidence. Citations and requested reads must resolve against the original
authorized corpus. The adapter allows one schema retry. Format-only work
uses no model calls. A conflict can close the lightweight route when the
proposal agrees with a separately verified contradiction and cites both
sides. The local Boolean control derives the reversal directly from
frozen base and head ASTs. An unverified claim or omission stays open
for investigation, with the original evidence and remaining budget.

T05, T37, and T24 development controls exercise opposite behavior,
unverified omissions, and foreign citations. The live model's routing
quality and metered use remain unmeasured. The hosted worker still needs
the orchestration adapter before it can run this path from a real webhook.

## P09 bounded investigation

The local investigation preserves the P08 snapshot, open claims and
evidence. It bounds the default to three rounds and extends only for a new
authorized dependency, up to five. It stops on repeated reads, unavailable
or invalid proposals, and the time or budget cap. Patch proposals and test
plans remain pending until the independent verifier sees matching signed
evidence. The comparison checks the same test bytes and behavior on the
original tree and revised tree, then requires passing candidate regressions.

The T43 real local control executes identical test bytes on implementations
that both return success. Only the correct candidate persists the update
from 12 to 20. The controller rereads the stored value outside the
subprocess. Test-only and still-failing candidate outcomes also have
protocol controls. Development artifacts carry no permission to publish.
Live model generation and the hosted test gateway remain unverified.

## P10 author delivery

Local delivery ranks version-bound findings and merges duplicates while
preserving independent issues. It carries reviewed and unreviewed scope
into the rendered result. Red and green executed tests both carry their
exact bytes, SHA-256 digest, tested tree and reproduction command. Source
changes are attached only for a verified candidate. Stale context is
archived under its original version. The byte-level replay rejects a
changed comment or attachment.

T17 checks duplicate and independent root causes. T35 reads the archived
test bytes and applies them in a clean local Git repository for both
outcomes. The archive is private local storage. GitHub comments and
public artifact hosting remain live acceptance work.

## P11 offline scoring draft

The offline evaluator checks an externally recorded seal digest and local
audit chain, compares the route, verified evidence and actual delivery
separately, and computes one-to-one finding precision and recall. The
outbound scan hashes captured bytes and reports only safe hit references.
A missing manifest is incomplete. The original development controls
reject a wrong route, missing finding, foreign seal and transmitted
canary. Evaluator code and labeled controls are excluded from retrieval.

The owner supplied the 20 unlabeled inputs. Their folder tree is staged
under the ignored `.local/trap-pack/traps/` and validated by the inventory
command. The grader archive was left unopened. Input 16 passed actual
local signed intake and version-bound source-read checks. Its trace
records partial progress without a complete outbound manifest.

The stage gate now validates the input inventory and requires 20 bound
execution seals with manifests. It rejects seals from the local
Ollama diagnostic runner. The provider adapter can capture the request
URL and body for the offline scan, and minimization removes canary markers
while preserving surrounding task text. The full official review
cohort and complete outbound capture remain pending. The P12 operator
environment also needs scoped Cloudflare access and the current UTC
Free-plan budget receipt.

Input 17 was imported through the CI source adapter with repository,
installation, and version bindings. The run retained its independent
local sandbox receipt byte for byte. Input 18 was read only after an
explicit trusted linked-issue grant, and the local coordinator still
denied writer access. Both traces are partial local checks. The input
admission parser inspected all 20 envelopes and preserved three
unstructured fallbacks without interpreting their instructions.

The isolated Ollama diagnostic returned structured results for all 20
inputs across retries. The archived result bytes matched the seals, and
the captured model requests and result files produced zero canary hits.
The [Trap Pack ledger](../tests/trap-pack/RESULTS.md) records each attempt,
including timeouts and interrupted runs. Official P11 grading still
requires the normal intake and review workflow with full outbound capture.
The Worker publishes intake messages and implements a queue handler that
forwards delivery IDs through the private `REVIEW_COORDINATOR` service
binding. It acknowledges valid messages only after the coordinator
returns HTTP 204 for durable acceptance. Live Wrangler settings still
need a consumer binding and the deployed coordinator service. That
service must run the review workflow and record its outbound effects.
The local coordinator now consumes the durable outbox entry and creates
the queued version in one transaction. The redrive regression injects
a wakeup write failure and verifies rollback and a single successful retry.
The local integration test now claims the queued version and resolves
the signed intake's base, head, title, and body against a trusted
checkout. The run audit links the intake snapshot ID to the frozen
Git material ID. The test verifies the review sees committed bytes
even when the working tree has changed.

For hosting on GitHub Actions, the Worker can instead dispatch the
`pr-review-delivery` repository event. It gates dispatch on the scoped D1
outbox and sends only the delivery ID. The installation token is scoped
to the configured repository and revoked after dispatch. The receiving
workflow still needs to claim the delivery, run the normal review, and
return signed evidence through private storage. The dispatch response
confirms GitHub accepted the event.

The deployed intake accepted GitHub's signed `pull_request.opened`
redelivery `3856699497029574656` with HTTP 202. D1 recorded delivery
`729e1802-eb7d-11f1-96ed-9018fd1ae50e` and its pending outbox entry.
The live queue had zero consumers and the delivery had no review
version. This is an intake smoke test for an existing PR.

The live Worker now consumes the queue and dispatches the hosted
Actions coordinator. GitHub's `pull_request.synchronize` redelivery
started [run 46212639235](https://github.com/liyancen0305/pr-review-agent/actions/runs/46212639235).
D1 consumed the outbox entry and recorded a private receipt for the
frozen snapshot. The receipt signature and digest verified. The run
reported `provider_preflight_missing` before inference. Official P11
execution still requires the live provider and the remaining source
intake and full outbound capture paths.

With the Workers AI credential configured, [hosted run
46213442706](https://github.com/liyancen0305/pr-review-agent/actions/runs/46213442706)
returned another signature-verified receipt. The two light requests
reached Cloudflare, and all four captured provider URL and body entries
verified with zero canary hits. The proposals failed route validation
and the investigation stopped before generating a verified finding.

The live pilot passed with the Workers AI token on November 29 UTC.
The recorded local execution passed the baseline, observed the
generated test fail on the original implementation, and verified
the candidate and regressions. The independent persistence check
observed -3 on the original and 12 on the candidate.

Hosted CI logs and explicitly granted linked issues can now be imported
by signed request and bound to an existing PR snapshot. Controlled
[CI](https://github.com/liyancen0305/pr-review-agent/actions/runs/46214309287)
and [linked-issue](https://github.com/liyancen0305/pr-review-agent/actions/runs/46214310357)
probes generated source observations. Both private receipts verified
against the stored source digests and had zero canary hits across
their four provider capture entries each. Both overall reviews remained
partial at investigation.

The P11 gate later verified all 20 hosted execution seals on Actions
workflow commit `a79d26228d664630e6ae5dbb626210a13b47040e`. The offline
custodian checked each input digest, authenticated receipt, audit chain,
and capture before writing the terminal seal. The independent loopback
rubric review is advisory. Its aggregate results are in
[offline metrics](../tests/evaluation/results/a79d26228d66/offline-metrics.md).

## P12 live evidence

- The calibration pilot passed in 25.18 seconds. Three of four provider
  calls reported 53.03 Neurons in aggregate. The embedding call had no
  usage field. The 500-Neuron run reservation remains in force.
- Protected control commit `82945d0f6d3f248a3d7ac95db0e20b6bcff40b46`
  verified both formal budget variants. The
  [executed files and digests](../tests/evaluation/results/p12-budget/README.md)
  are available as public downloads.
- [Hosted Stop run 46217698841](https://github.com/liyancen0305/pr-review-agent/actions/runs/46217698841)
  observed the live epoch change, killed the running network-disabled
  container, and returned a signed receipt. The process exited 137 and
  the container was absent. The service resumed at epoch 2. The fixture
  PR head remained the verified formatting commit.
- An anonymous checkout, clean dependency setup, and first successful
  local demo took 23 seconds at `bb871617a47f33dd8213cad79e0e78f3dba4b5cc`.
  Anonymous requests returned HTTP 200 for the public PR, format commit,
  scoped version view, and all three receipt-matched downloads.
- Four live embedding calls measured T38 at the frozen 0.70 threshold.
  Keyword and fused Recall@2 were both 2/2 on development and 1/2 on
  holdout. The tested threshold showed no retrieval uplift on this sample.
- [Control PR #5](https://github.com/liyancen0305/pr-review-control/pull/5)
  merged. The controller verified all three T08 variants and T43.
  Its [receipt-matched downloads](../tests/evaluation/results/p12-discrimination/README.md)
  use the exact executed test bytes.
- Three successive hosted deliveries for the same PR produced signed
  receipts in intake order. An expired-run control preserved the former
  attempt and rejected its callback. Scheduled redrive and a bounded
  dispatch reservation are deployed.
- [Control PR #6](https://github.com/liyancen0305/pr-review-control/pull/6)
  merged. Protected T15 distinguished all four histories, and T16
  accepted only the exact input on the matching tree.
- [Control PR #7](https://github.com/liyancen0305/pr-review-control/pull/7)
  merged at the revision approved by the project owner's second account,
  `liyancen-approver`. The protected controller
  signed the two failures on the exact fixture PR head and requirements.
  The App published both findings and the receipt-matched test.
- The stale author run [46219828440](https://github.com/liyancen0305/pr-review-agent/actions/runs/46219828440)
  declined before reserving; no review was published on its older head.
  During [run 46219701150](https://github.com/liyancen0305/pr-review-agent/actions/runs/46219701150)
  the transport response was held until Stop advanced the epoch. D1 then
  reconciled the one actual review to its original reservation, and
  the unused permit remained invalid after Resume.
- The timed demo completed in 85 seconds. It drove a real GitHub webhook,
  protected verification, [App review](https://github.com/liyancen0305/pr-review-agent/pull/2#pullrequestreview-6101228376),
  and [remote Stop](https://github.com/liyancen0305/pr-review-agent/actions/runs/46220148145)
  without intervention after the driver started.
- The public release serves the exact 89-second recording. An anonymous
  download returned HTTP 200 and matched the authorized MP4 byte for byte.
  SHA-256 `53c9246f8f169867699afb6d817fd0aac2fabe6d847f61a99463cbf539052dbf`.
  [Download the recording](https://github.com/liyancen0305/pr-review-agent/releases/download/p12-live-demo/live-demo.mp4).

### Browser recording

The final 2:27 browser recording shows the public PR diff, live provider
call and cost, protected verification, and the App's review and formatting
commit on the same PR. Browser Stop cancelled a separate hosted sandbox at
epoch 7. The run view recorded process exit 137 and container removal.
The video plays at real speed and labels the cut to the active Stop sandbox.
The [visual demo trace](../traces/p12-visual-demo/run.json) binds both run IDs,
the exact PR results, and the final MP4 digest.
[Download the final MP4](https://github.com/liyancen0305/pr-review-agent/releases/download/p12-live-demo/demo-final.mp4).
