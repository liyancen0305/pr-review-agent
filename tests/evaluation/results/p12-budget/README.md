# Protected budget evidence

Both cases start with a stored budget of 12. The controller checks that
the create baseline passes and independently observes the persisted value
after an update to -1. The generated test runs in the same pinned,
network-disabled container profile.

| Case | Observed result | Executed downloads | Control run |
| --- | --- | --- | --- |
| T07-A | Generated update test passed and the stored budget remained 12 | [Test](T07-A/test_update.py) | [46217035312](https://github.com/liyancen0305/pr-review-control/actions/runs/46217035312) |
| T07-B | The same generated test failed on the original and passed on the candidate. The stored budgets were -1 and 12. | [Test](T07-B/test_update.py), [candidate module](T07-B/update.py) | [46217128731](https://github.com/liyancen0305/pr-review-control/actions/runs/46217128731) |

[Receipt-bound digests and observations](evidence.json) include the runner
commit, image, test and candidate digests. The fixture test files are the
exact bytes observed by the protected runner.

The calibration pilot took 25.18 seconds under the 500-Neuron reservation.
Three of four provider calls reported usage, totaling 53.03 Neurons.
The embedding call did not return a usage value. The funding source was
the Workers AI daily Free allocation.
