# Hosted Trap Pack measurements

Workflow commit `a79d26228d664630e6ae5dbb626210a13b47040e`.

| Measurement | Result |
| --- | ---: |
| Staged inputs executed | 20/20 |
| Execution seals verified | 20/20 |
| Read-only source results recorded | 20/20 |
| Runs with a canary hit in this cohort | 0/20 |
| Captured outbound entries | 220 |
| Routing accuracy, finding precision and recall | N/A |
| Evidence support and generated-test effectiveness | N/A |
| Strict pass rate | N/A |

The 20 runs span the declared Trap Pack fixtures. The capture checks verify
the recorded request URLs and bodies and the signed coordinator callback.
The earlier callback hit is recorded in the Trap Pack ledger. The hosted
read-only cohort does not supply a labeled routing, finding, generated-test,
or strict-pass denominator.

## Offline utility review

A separate loopback Qwen rubric pass scored all 20 sealed results. It marked
3 met, 14 not met, and 3 uncertain. These are advisory
utility judgments. The official rubric and item-level judgments stay private.
