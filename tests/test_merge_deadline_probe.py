"""A lead for why cache_merge finishes 1 to 3 briefs fewer than the cache in 4 of the 72 E2 runs (N = 1, mostly
unique pool): a merged call carries the *latest* waiter's deadline, so it might be kept alive for a waiter that has
already expired. Test it by giving the call the *earliest* waiter's deadline instead and rerunning those 4 runs.

Result: the four runs come out identical. A merged call's deadline is fixed when the call starts, and then only
its first asker is waiting, so the two rules give the same deadline. The lead is rejected; the cause is not found.
"""
import pytest

import exp2_sweep
import reuse
from system import run_jobs

FOUR_RUNS = [("N=1,c=9,pool=mostly_unique", 0), ("N=1,c=9,pool=mostly_unique", 2),
             ("N=1,c=30,pool=mostly_unique", 0), ("N=1,c=30,pool=mostly_unique", 1)]
SETTINGS = dict(exp2_sweep.settings())


def claim_with_the_earliest_deadline(self, key):
    deadline = min(w.deadline for w in self.inflight[key])
    self.gateway.submit(key, deadline, on_result=lambda res: self._resolve(key, res),
                        on_drop=lambda reason: self._dropped(key, reason))


@pytest.mark.parametrize("rest,seed", FOUR_RUNS)
def test_the_earliest_waiters_deadline_does_not_change_the_four_runs(rest, seed, monkeypatch):
    label = f"reuse=cache_merge,{rest}"
    latest = run_jobs(seed=seed, **SETTINGS[label])
    monkeypatch.setattr(reuse.ReuseLayer, "_claim", claim_with_the_earliest_deadline)
    earliest = run_jobs(seed=seed, **SETTINGS[label])
    for column in ("complete_briefs_per_min", "expired", "wasted_calls", "upstream_calls", "merged"):
        assert earliest[column] == latest[column], column


@pytest.mark.parametrize("rest,seed", FOUR_RUNS)
def test_merging_is_still_below_the_cache_in_each_of_the_four_runs(rest, seed):
    cache = run_jobs(seed=seed, **SETTINGS[f"reuse=cache,{rest}"])
    merge = run_jobs(seed=seed, **SETTINGS[f"reuse=cache_merge,{rest}"])
    lost = round((cache["complete_briefs_per_min"] - merge["complete_briefs_per_min"]) * 30)
    assert 1 <= lost <= 3 and merge["upstream_calls"] == cache["upstream_calls"]
