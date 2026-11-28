# Enforced controls and remaining work

| Control | Enforcing symbol | Executed control / limitation |
|---|---|---|
| P01 network and credential isolation | `tools/preflight/isolate.py:restrict` | `test_local_isolation`: denied socket and private file read; cleared environment |
| V08 provider shape validation | `provider.validate` | invalid enum, dimension, NaN and boolean component controls; later citation validation pending |
| P01 bounded retry / reservation | `provider.Adapter.call` | malformed/timeout stop after two attempts; zero-budget denies dispatch; durable shared quotas pending P03 |
| Developer material exclusion | `preflight.pilot` explicit five-file packet | no whole-repository enumeration; complete runtime isolation checks pending P07/P11 |
| P01 business evidence | `preflight.run_tests` and controller persistence read | real head/candidate/regression subprocesses; protected signed receipts pending P04 |
| V01 intake authentication | `src/worker.ts:intake` | five T18 development variants; denied requests create zero outbox rows |
| V02 immutable requirements | `snapshot.freeze`, immutable SQLite triggers | frozen Git reads and same-SHA A/B/A control; missing history disables format eligibility |
| V03/V17 local snapshot reads | `snapshot.allowed_path` | traversal, symlink, planning-file marker and grading-path denial; index/cache/replay checks await P07/P11 |
| V19 ordered versions | `state.State.claim`, `transition` | concurrent recoverers, A/B/C FIFO, independent PR progress and predecessor gap denial |
| V12 reservations | `state.State.reserve`, `receipt` | two SQLite clients compete for final allowance; unknown usage stays reserved |
| V14 unknown effects | `state.State.sent`, `receipt` | controlled unknown write cannot resend or seal; real writer awaits P05 |
| V16 append-only events | SQLite triggers, `state.State.verify` | mutation denied; chain gaps and truncated tail fail against an external head |
| V15 stop epoch groundwork | `state.State.stop`, `resume` | unused intent revoked and old lease invalid after resume; real cancellation awaits P06 |

P01 is a trusted development fixture runner, not a public arbitrary-code sandbox.
The local Linux Landlock/seccomp profile fails closed if unsupported. The planned
container runner cannot currently execute: namespace creation returns permission
denied. No public code-execution endpoint is enabled.

V01–V23 release acceptance remains pending unless a stage handoff supplies a
specific enforcement function, executed outcome and trace. No model proposal
currently has GitHub write authority. Official answer keys are never implementation
inputs and must remain in the external offline evaluator.
