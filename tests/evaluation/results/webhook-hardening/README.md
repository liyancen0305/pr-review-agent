# Webhook hardening development evidence

Baseline `e4cf66ba6b81576afb710e1719892e037fd4726f`. Eight owner trace directories
were untracked at the start. The initial shell startup failed with Bubblewrap
`RTM_NEWADDR: Operation not permitted`. The baseline run after shell access was
restored passed 121 Python tests and 14 Worker tests. Repo-wide Ruff 0.9.10
found 15 existing lint violations and 13 existing format differences in
archived outputs, traces, and the SQLite test bridge. The project's lint and
format gate targets `src`, `tools`, and `tests/unit`.

## Before and after

The original cohort reproduces the five edge cases requested for mechanical
formatting. The adjacent cohort freezes three additional path and target-branch
controls. Both builds ran against temporary Git repositories with identical
fixture recipes, pinned Ruff 0.9.10, absent AI credentials, and a $0 cash ceiling.
Fixture labels were derived from the authored Git patch, and their expected
routes were declared before running either build. The expected outcome for a
no-op was no commit. A nonempty format candidate required independent
verification and an authorized write. Changes outside the format route
required a business review and any resulting author delivery.

| Metric | Original before | Original after | Adjacent before | Adjacent after |
| --- | ---: | ---: | ---: | ---: |
| Mechanical routing accuracy | 3/5 | 5/5 | 1/3 | 3/3 |
| Exact changed-path support | 4/5 | 5/5 | 1/3 | 3/3 |
| Explicit correct route through the local hosted entry | 0/5 | 5/5 | 0/3 | 3/3 |
| Verified strict passes per planned fixture | 0/5 | 1/5 | 0/3 | 1/3 |
| Generated-test effectiveness | N/A (0/0) | N/A (0/0) | N/A (0/0) | N/A (0/0) |
| Finding precision and recall | N/A (0/0 each) | N/A (0/0 each) | N/A (0/0 each) | N/A (0/0 each) |

The unchanged README caused a spurious review route in the baseline. The
diverged target caused a false attribution of `tax.py` alongside `prices.py`.
The fresh controls showed the same failure for target-only `README.md` and
`tax.py` changes. The after build routes unchanged excluded paths consistently
and still sends genuinely changed unsupported or denied paths to review.
The three original nonempty format candidates and one adjacent nonempty
candidate reached the verifier boundary. Each cohort's one no-op produced
a terminal format result. Real inference and Neuron usage are unmeasured.
The verified strict passes are the terminal no-ops with zero branch writes.
Cases with an unavailable external outcome contribute no verified pass.
A behavioral pass rate for ordinary protected and author-facing outcomes
remains unavailable.
[Before trace rows](before.jsonl) · [After trace rows](after.jsonl)

## Ordinary signed local path

An additional local integration sent a signed webhook for PR 73 to the Worker
with its SQLite-backed D1 adapter. The actual Python hosted coordinator
claimed the request over local HTTP, used Git and pinned Ruff, replayed the
audit, and stored a private version-bound receipt. The candidate contained
only `prices.py` and made zero model calls. The first blocked assertion was
the independently verified receipt for that candidate. The author delivery
and verifier completion were both unobserved, and the branch had zero writes.
[Signed local receipt result](signed-local.json)

The Worker test used two competing signed PR reservations for a budget that
could fit one. It observed one grant, rejected the duplicate, denied new
reservations under Stop and the original lease after Resume, and reconciled
the winning attempt's usage idempotently against its original run. The queue
acknowledged the cancelled delivery before and after Resume with zero
GitHub transport calls. A separate test observed a FIFO retry followed by
one successful dispatch after its predecessor completed. The provider schema
correction used a second authorization and made zero further provider
transport calls after denial. These were local Worker and protocol controls.

T33 returned `execution_verified` on the baseline with a synthetic cohort
of 20 clean canary observations. The after build exercised a passing,
failing, inconclusive, missing, and foreign-cohort summary on the same synthetic
cohort. T47 continued to check execution and canaries independently. The
official inputs and answers were outside this development comparison.
The archived execution report retains its original quality fields.

## Acceptance scope

T01, T05, T07-B, T21, T22, T28, T35, T40, and T48 passed their existing local
component gates. T07-A, T08, T33, and T47 lack complete existing development
case mappings. T33 and T47 also have the synthetic check described above.
The local Python isolation test ran with Landlock. The signed ordinary PR
exercise supplied no real inference, external verifier receipt, author-visible
review, or branch write. The protected controller and installed writer path
are scoped to fixtures. Full ordinary PR acceptance, live exact-head CI
reuse, and business test and author-delivery comparison remain open.
