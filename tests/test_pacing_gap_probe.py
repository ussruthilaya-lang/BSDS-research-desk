"""A lead for the two deployed N = 3 no-reuse points that finish 26% and 30% fewer briefs than the simulator: the
deployed system makes 3% to 4% fewer provider calls, so its effective pacing gap is a little longer than 3 s (the
gateway adds RD_PACING_SAFETY_REAL_MS = 5 real ms to each gap, which is 50 simulated ms, 1.7%, at RD_TIME_SCALE=0.1,
plus the network hop). Test it: rerun the simulator with a 3.09 s gap (3% longer) on the same jobs.

Result (pinned below): fewer calls and fewer on-time briefs, towards the deployed values but not all the way.
Consistent with the lead, not proof: the deployed gap was not measured.
"""
import exp2_sweep
import system

REAL_BACKEND = system.Backend  # captured once: run() replaces system.Backend for the test
LABEL = "reuse=none,N=3,c=9,pool=hot"
DEPLOYED = {0: dict(calls=599, on_time=15), 1: dict(calls=595, on_time=36), 2: dict(calls=584, on_time=16)}


def run(seed, pacing, monkeypatch):
    monkeypatch.setattr(system, "Backend", lambda *a, **k: REAL_BACKEND(*a, pacing=pacing, **k))
    return system.run_jobs(seed=seed, **dict(dict(exp2_sweep.settings())[LABEL], drain=True))


def test_a_three_percent_longer_gap_moves_the_simulator_towards_the_deployed_system(monkeypatch):
    plain = {s: run(s, 3.0, monkeypatch) for s in (0, 1, 2)}
    longer = {s: run(s, 3.09, monkeypatch) for s in (0, 1, 2)}
    assert [plain[s]["on_time_correct"] for s in (0, 1, 2)] == [23, 36, 21]
    assert [longer[s]["on_time_correct"] for s in (0, 1, 2)] == [20, 36, 17]
    for s in (0, 1, 2):
        assert longer[s]["violations"] == 0
        assert longer[s]["upstream_calls"] < plain[s]["upstream_calls"]
        assert abs(longer[s]["upstream_calls"] - DEPLOYED[s]["calls"]) < abs(plain[s]["upstream_calls"] - DEPLOYED[s]["calls"])
    for s in (0, 2):  # seed 1 matches on on-time briefs already
        assert abs(longer[s]["on_time_correct"] - DEPLOYED[s]["on_time"]) < abs(plain[s]["on_time_correct"] - DEPLOYED[s]["on_time"])


def test_a_gap_of_3_15_seconds_matches_the_deployed_calls_and_seeds_0_and_2(monkeypatch):
    """The gap measured on AWS (results/deployed/e2_aws_2026-12-13_gaps.csv: median 3.15 to 3.16 s)."""
    longer = {s: run(s, 3.15, monkeypatch) for s in (0, 1, 2)}
    assert [longer[s]["on_time_correct"] for s in (0, 1, 2)] == [16, 32, 14]
    assert [longer[s]["upstream_calls"] for s in (0, 1, 2)] == [598, 592, 579]
    for s in (0, 1, 2):
        assert abs(longer[s]["upstream_calls"] - DEPLOYED[s]["calls"]) <= 5  # within 1%
        assert longer[s]["violations"] == 0
    for s in (0, 2):
        assert abs(longer[s]["on_time_correct"] - DEPLOYED[s]["on_time"]) <= 2
    assert abs(longer[1]["on_time_correct"] - DEPLOYED[1]["on_time"]) == 4  # seed 1 is the one that does not match
