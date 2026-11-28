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
