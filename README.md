# PR Review + Small-Fix Agent — Agentware Track 5

A Python/Ruff/pytest PR-review agent under development. The intended trigger is a
signed GitHub pull-request event. The author receives evidence, runnable tests,
and proposed source fixes; automated branch writes are restricted to independently
verified formatting. Semantic patches and tests remain author-applied.

**Recorded P12 fixture acceptance.** The deployed Worker accepts
signed GitHub intake and dispatches the hosted coordinator through Cloudflare
Queues. The coordinator returns signed evidence to D1. P11 verified 20 hosted
Trap Pack execution seals. The current evidence check verifies 20 of the 21
core groups. The cohort-bound offline behavioral check failed T33.
The 1:59 browser recording follows fixture PR #2 from trigger through protected
verification to the review and App formatting commit. It also shows the PR #3
abstention and the authenticated Stop audit for a separate sandbox run.
[Download the live demo](https://github.com/liyancen0305/pr-review-agent/releases/download/p12-live-demo/demo-final-track5.mp4) ·
[Run view](https://pr-review-agent.liyancen-pr-review.workers.dev/runs/2d8ea3a33c3396a906cc3ade0af1a70f01839be15ef705eea655ae9b59e3bf6b) ·
[Trace](traces/p12-visual-demo-nov29/final-cut.json).

## Try the local pilot

Requires Linux with Landlock ABI ≥3, libseccomp, Python 3.12, Node 18+ and Git. Tested tool
pins: pytest 8.3.4, Ruff 0.9.10. Dependency installation needs internet access;
the fixture subprocess has no network or credential access.

```sh
git clone https://github.com/liyancen0305/pr-review-agent.git
cd pr-review-agent
make setup
make demo
make check STAGE=P06
```

`make demo` prints the pilot trace path, a formatting trace path, and the
SHA of the temporary formatting commit. A successful record contains four real test
receipts: existing create tests pass, the new update test fails on the original
code, the identical test passes on the candidate, and affected regressions pass.
The controller independently reads the persisted record after each execution.
These are development-fixture outcomes. An anonymous cold clone through its
first local demo took 23 seconds on the measured Linux host.

```sh
make preflight MODE=dev SCENARIO=malformed
make preflight MODE=dev SCENARIO=timeout
make preflight MODE=dev SCENARIO=retry
make preflight MODE=dev SCENARIO=budget
make preflight MODE=live
```

Malformed, timeout and budget controls intentionally return exit 2 with a partial
record. Missing live configuration also returns exit 2 and names only variable
names. See [.env.example](.env.example). Credentials belong in operator environment
variables; they never enter fixture subprocesses. Live mode additionally requires
an operator-supplied current UTC budget receipt (`utc_date`, `source`,
`remaining_free_neurons`, `competing_traffic: false`) and confirmed Free plan.
The pilot uses a provisional 500-Neuron reservation, leaves 1,000 for core/demo
work, and retains unknown usage as reserved. Actual usage is explicitly unmeasured
unless backed by provider observations. The cash ceiling is $0; paid overage is
not authorized. The owner verified the account externally and measured the
pilot model rates. Live run usage and budget receipts remain pending.

Model IDs and REST schemas follow Cloudflare's official documentation:
[Granite](https://developers.cloudflare.com/workers-ai/models/granite-4.0-h-micro/),
[Qwen Coder](https://developers.cloudflare.com/workers-ai/models/qwen2.5-coder-32b-instruct/),
[BGE M3](https://developers.cloudflare.com/workers-ai/models/bge-m3/).
Cloudflare's [pricing documentation](https://developers.cloudflare.com/workers-ai/platform/pricing/)
describes the Free plan quota. The owner's external smoke test measured about
0.002 Neurons/token for Granite and 0.06 for Qwen, and observed 1024-dimensional
BGE embeddings.

## Worker deployment and operator controls

Run `make worker-dry-run` to build with the deployment bindings. Run
`make worker-local-config` for a credential-free Wrangler config at
`.local/wrangler.local.json`. It binds local D1 and Queues and omits Workers AI
because Wrangler's AI binding connects remotely. The local checks do not call AI.

For live deployment, use an operator-owned Wrangler config beside the checked-in
config with the actual D1 database ID, Queue name, and installation-to-repository
ID mapping. Set `PUBLIC_RUN_REPOSITORY_IDS` only for repositories whose run
summaries are public. Provision the D1 database and Queue on the authorized
account, then run:

```sh
make deploy WRANGLER_CONFIG=wrangler.operator.json
```

The operator environment needs `CLOUDFLARE_ACCOUNT_ID` and
`CLOUDFLARE_API_TOKEN`. Put `GITHUB_WEBHOOK_SECRET` and `STOP_TOKEN` in the
Worker's secret store for that config. Keep `APP_PRIVATE_KEY` in the GitHub
`pr-review-writer` environment and `RUNNER_RECEIPT_KEY` in controller and writer
environments. The intake Worker does not need either key. The GitHub App
installation remains scoped to the demo repository. Set its webhook URL to
the deployed Worker's `/webhook` and use the matching webhook secret during
P12 live setup.

The operator sends an authenticated POST with the `STOP_TOKEN` as a bearer
token to `/operator/stop` or `/operator/resume`. A Stop epoch revokes queued
work and records cancellation intents for in-flight sandbox requests.
T28 observes cancellation of a real local subprocess. T48 uses a controlled
writer response to verify that sent work remains reconcilable and a revoked
permit cannot be reused. The hosted coordinator supports authenticated Stop, and the run view shows
the signed cancellation audit for the remote sandbox.

## Intended workflow and trust boundaries
![PR notification workflow: GitHub webhook to Cloudflare Worker, D1 and Queues, then GitHub Actions](docs/pr-review-workflow.png)

These diagrams describe the target architecture; the local pilot, signed intake
and frozen Git snapshots are implemented. Later stage gates verify the remaining components.

```mermaid
flowchart LR
  PR[Signed PR event] --> Snapshot[Frozen code and requirements]
  Snapshot --> Static[Static and trusted CI checks]
  Static --> Format[Verified formatting route]
  Static --> Light[Lightweight triage]
  Light --> Deep[Bounded investigation]
  Deep --> Runner[Independent test receipts]
  Runner --> Result[Findings and author artifacts]
  Format --> Gate[Replay and write permit]
  Result --> Gate
  Gate --> Delivery[Current PR or historical result]
```

```mermaid
flowchart TD
  Worker[Worker receiver] --> D1[D1 versions and audit]
  D1 --> Queue[Queue wakeups]
  Queue --> Gateway[Trusted tool gateway]
  Gateway --> Models[Models propose only]
  Gateway --> Runner[Protected runner signs receipts]
  Runner --> Validator[Independent validator grants permits]
  Validator --> Writer[Sole GitHub writer sends]
  Operator[Authenticated operator] --> Stop[Stop epoch controller]
  Stop --> Gateway
  Stop --> Writer
  D1 --> Seal[Sealed evidence]
  Seal --> Grader[Offline evaluator grades]
```

## Evidence and delivery status

The ordinary signed webhook freezes author changes from the merge base to the PR
head. The hosted coordinator can derive pinned Ruff bytes without AI credentials.
An empty delta ends the formatting route without a commit. A nonempty delta
requires a protected verification receipt and writer permit. The external
controller and App writer workflow are scoped to the fixture. Ordinary PRs get a
commit-bound syntax abstention from `github-actions[bot]` when the parser rejects a
changed Python file. Nonempty format candidates on ordinary PRs reach the
protected verification boundary with a private receipt. Business test and patch proposals
also await protected verification and author delivery.

Fixture reviews and formatting commits are published by the GitHub App.
New bot reviews and fixture formatting commit messages link to the matching
Worker run view at `/runs/<snapshot-id>`. The Worker landing page lists recent public runs. The fixture run view shows
live progress and offers authenticated Stop for the active sandbox.
The control-repository approver, `liyancen-approver`, is the project owner's
second account. The branch protection approval is account separation within
the project owner's accounts.

T33 reports execution evidence, canary coverage and a separate behavioral verdict.
Pass an offline aggregate with `python -m tools.live_cases --case T33 --grader-summary PATH`.
Execution seals and clean canaries establish execution coverage. T33 passes once the
offline aggregate for the exact sealed cohort reports all tasks met. The archived
execution report preserves its original null quality metrics.


- Fixture PR and verified App format commit [956be07](https://github.com/liyancen0305/pr-review-agent/commit/956be071c06741a6da760f0b828606bf54c19406).
- [Worker landing page](https://pr-review-agent.liyancen-pr-review.workers.dev/).
- [Public run view](https://pr-review-agent.liyancen-pr-review.workers.dev/runs/fd08c40b4bc669345868db2a6a100ac4f4eef7e643b265141c7d911f7b271384) for the first hosted PR intake.
- [Protected budget evidence and executed downloads](tests/evaluation/results/p12-budget/README.md).
- [Protected empty-input and persistence discrimination](tests/evaluation/results/p12-discrimination/README.md).
- [Live author review with both findings and the executed test](https://github.com/liyancen0305/pr-review-agent/pull/2#pullrequestreview-6101228376).
- Protected container evidence for the fixture is available in [controller run 46199073522](https://github.com/liyancen0305/pr-review-control/actions/runs/46199073522).
- Local P01 runner uses Landlock filesystem rules and seccomp network denial.
  It is not a substitute for formal protected-runner evidence.
- [Trap Pack execution ledger](tests/trap-pack/RESULTS.md) and
  [offline measurements](tests/evaluation/results/a79d26228d66/offline-metrics.md).
  The grader archive is used only by the offline evaluator.
- [Stage handoff](docs/handoff.md), [agent scope](AGENT.md), [safety](SAFETY.md),
  [configuration](.agentware.toml), [license](LICENSE), [traces](traces/),
  [Trap Pack status](tests/trap-pack/RESULTS.md).

The exact developer playbook lives at `docs/implementation-prompts.md`. It and
this judge-facing README must never be indexed or sent to a runtime model.
Public deployment and recording must be verified before claiming release readiness.
