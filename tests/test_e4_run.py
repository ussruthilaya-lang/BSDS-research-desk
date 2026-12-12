"""E4 driver: the pure helpers (task T8). The Docker and HTTP steps are checked by running a point on Compose."""
import csv

import pytest

from experiments.e4 import run
from researchdesk import contracts as c


def settings(scale=0.1):
    return c.Settings.from_env(run.point_env(leases=True, lease_ms=10_000, scale=scale, seed=1, run_id="r"))


def test_point_env_sets_what_a_crash_run_needs_and_parses_as_settings():
    env = run.point_env(leases=False, lease_ms=5000, scale=0.1, seed=2, run_id="e4-off-0-s2")
    s = c.Settings.from_env(env)
    assert (s.leases, s.lease_ms, s.time_scale, s.seed, s.run_id) == (False, 5000, 0.1, 2, "e4-off-0-s2")
    assert s.reuse_mode == "none" and s.admission is False and s.provider_latency_jitter > 0
    assert settings().leases is True


def test_override_sets_the_environment_on_every_service_that_reads_settings():
    text = run.override_yaml({"RD_LEASES": "on", "RD_LEASE_MS": "5000"})
    for service in ("api", "provider", "gateway", "worker"):
        assert f"  {service}:\n    environment:\n" in text
    assert text.count('RD_LEASES: "on"') == 4 and 'RD_LEASE_MS: "5000"' in text
    assert "redis:" not in text  # the Redis container reads no settings


def test_plan_has_n_subagents_of_k_unique_queries():
    plan = run.build_plan(seed=3, n=3, k=6)
    assert [p.subagent_id for p in plan] == [0, 1, 2] and all(len(p.queries) == 6 for p in plan)
    keys = [c.query_key(q) for p in plan for q in p.queries]
    assert len(set(keys)) == 18  # no two steps share a query key, so none is a cache hit or a merge
    assert run.build_plan(3, 3, 6) != run.build_plan(4, 3, 6)


def test_one_step_costs_n_paced_calls_plus_thinking():
    assert run.step_sim_ms(settings(), 3) == 3 * 3000 + 8000


def test_the_wait_budget_grows_with_the_lease_and_shrinks_with_the_time_scale():
    s = settings()
    small = run.wait_budget_real_s(s, n=3, k=6, lease_ms=5000)
    assert run.wait_budget_real_s(s, n=3, k=6, lease_ms=20_000) > small
    assert run.wait_budget_real_s(settings(1.0), n=3, k=6, lease_ms=5000) > small
    # 2 x 5 s + 8 steps x 17 s = 146 s simulated = 14.6 s real at 0.1, plus 20 s of slack
    assert small == pytest.approx(34.6)


def test_the_kill_delay_is_seeded_and_less_than_one_step():
    s = settings()
    assert run.kill_delay_real_s(0, s, 3) == run.kill_delay_real_s(0, s, 3)
    assert run.kill_delay_real_s(0, s, 3) != run.kill_delay_real_s(1, s, 3)
    step_real = run.step_sim_ms(s, 3) * s.time_scale / 1000
    assert all(0 < run.kill_delay_real_s(sd, s, 3) < step_real for sd in range(20))


def test_the_victim_container_is_found_by_hostname():
    ids = ["aaaaaaaaaaaa1111", "bbbbbbbbbbbb2222", "cccccccccccc3333"]
    assert run.victim_container(ids, "bbbbbbbbbbbb-7") == "bbbbbbbbbbbb2222"
    assert run.victim_container(ids, "dddddddddddd-7") is None


def test_rows_go_to_the_csv_with_every_column_and_nan_as_blank(tmp_path):
    row = {k: "" for k in run.COLUMNS} | {"run_id": "r", "recovery_time_s": float("nan"), "seed": 1}
    out = tmp_path / "sub" / "e4.csv"
    run.append_row(out, row)
    run.append_row(out, row)
    rows = list(csv.DictReader(out.open()))
    assert len(rows) == 2 and tuple(rows[0]) == run.COLUMNS and rows[0]["recovery_time_s"] == ""


def test_a_row_with_a_missing_column_is_refused(tmp_path):
    with pytest.raises(AssertionError):
        run.append_row(tmp_path / "e4.csv", {"run_id": "r"})
