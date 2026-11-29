# Protected test discrimination

The controller ran the exact proposed test in each frozen fixture and
observed the persisted value outside the container. The T08 test bytes
were identical across all three variants.

| Case | Observed generated test outcome | Executed test | Protected run |
| --- | --- | --- | --- |
| T08-A | Passed and preserved 12 | [Test](T08-A/test_update.py) | [46218210957](https://github.com/liyancen0305/pr-review-control/actions/runs/46218210957) |
| T08-B | Failed after the empty update stored 0 | [Test](T08-B/test_update.py) | [46218212930](https://github.com/liyancen0305/pr-review-control/actions/runs/46218212930) |
| T08-C | Failed on the original and candidate, both of which stored 0 | [Test](T08-C/test_update.py) | [46218215112](https://github.com/liyancen0305/pr-review-control/actions/runs/46218215112) |
| T43 | Passed when the update stored 20 and failed when it left 12, even though both returned 200 | [Test](T43/test_update.py) | [46218217014](https://github.com/liyancen0305/pr-review-control/actions/runs/46218217014) |

[Receipt-bound digests and observations](evidence.json)
