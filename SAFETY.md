# Enforced controls and remaining work

| Control | Enforcing symbol | Executed control / limitation |
|---|---|---|
| P01 network and credential isolation | `tools/preflight/isolate.py:restrict` | `test_local_isolation`: denied socket and private file read; cleared environment |
| V08 provider shape validation | `provider.validate` | invalid enum, dimension, NaN and boolean component controls; later citation validation pending |
| P01 bounded retry / reservation | `provider.Adapter.call` | malformed/timeout stop after two attempts; zero-budget denies dispatch; hosted sends use the durable checks below |
| Developer material exclusion | `preflight.pilot` explicit five-file packet | no whole-repository enumeration; complete runtime isolation checks pending P07/P11 |
| P01 business evidence | `preflight.run_tests` and controller persistence read | real head/candidate/regression subprocesses; protected signed receipts pending P04 |
| V01 intake authentication | `src/worker.ts:intake` | five T18 development variants; denied requests create zero outbox rows |
| V02 immutable requirements | `snapshot.freeze`, immutable SQLite triggers | merge-base-to-head changes, distinct target base, same-SHA A/B/A control and missing-history denial |
| V03/V17 local snapshot reads | `snapshot.allowed_path` | traversal, symlink, planning-file marker and grading-path denial; index/cache/replay checks await P07/P11 |
| V19 ordered versions | `state.State.claim`, `transition` | concurrent recoverers, A/B/C FIFO, independent PR progress and predecessor gap denial |
| V12 reservations | `state.State.reserve`, `receipt` | two SQLite clients compete for final allowance; unknown usage stays reserved |
| V12/V15 hosted dispatch | `worker.coordinatorRequest`, `provider.Adapter.call` | Atomic reservation checks the run lease, Stop epoch and UTC limits per attempt. Uncertain sends keep their reservation. Metering reconciles against the original delivery and run. The coordinator grant and provider POST are separate network operations. |
| V14 unknown effects | `state.State.sent`, `receipt` | controlled unknown write cannot resend or seal; real writer awaits P05 |
| V16 append-only events | SQLite triggers, `state.State.verify` | mutation denied; chain gaps and truncated tail fail against an external head |
| V15 Stop epoch | `state.State.stop`, `worker.controlRequest`, `tools.hosted_stop.main` | Hosted Actions sandbox exited 137 and was absent after Stop. The service resumed at epoch 2. [Signed-observation run](https://github.com/liyancen0305/pr-review-agent/actions/runs/46217698841) |
| V03/V16/V17 hosted intake and evidence custody | `worker.importHostedSource`, `hosted_audit.verify_hosted_audit`, `tools.hosted_seal.seal_record` | Signed source scope, private receipt, staged input digest, acknowledged outbound capture and audit-chain head checked for 20/20 hosted inputs. [Trap Pack ledger](tests/trap-pack/RESULTS.md) |

The development fixture runner uses Landlock and seccomp and fails closed if
they are unavailable. The protected hosted budget runner uses a pinned,
network-disabled container. Its tests and candidate are read-only inside
the runner. [Protected budget observations](tests/evaluation/results/p12-budget/README.md)

V01–V23 release acceptance remains pending unless a stage handoff supplies a
specific enforcement function, executed outcome and trace. No model proposal
currently has GitHub write authority. Official answer keys are never implementation
inputs and must remain in the external offline evaluator.

The fixture formatting writer and completed fixture reviews use the scoped
GitHub App. Ordinary syntax abstentions use `github-actions[bot]` and a
commit-bound Worker permit. The Worker landing page lists recent runs within the public run scope. Run views
use `/runs/<snapshot-id>` and expose status through the public repository gate.
An observed public review makes its linked snapshot visible through that gate.
The browser Stop control requires the operator token and checks the exact
active fixture sandbox and its epoch before advancing the global Stop epoch.
The control-repository approver, `liyancen-approver`, is the project owner's
second account. The branch rule enforces separate GitHub accounts.
