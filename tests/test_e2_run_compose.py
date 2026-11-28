"""The driver that runs the Experiment 2 points on the deployed system (task S9).

Only the planning is tested: it needs a live stack (provider and gateway services, not on main yet) to run.
"""
from pathlib import Path

import pytest

import sweep
from experiments.e2 import points, run_compose

OUT = Path("results/deployed/e2_test.csv")


def plan(**overrides):
    args = dict(out=OUT, modes=points.REUSE_MODES, names=list(points.POINTS), seeds=points.SEEDS, done=set(),
                workloads=Path("experiments/e2/workloads"), scale=0.1, workers=4)
    args.update(overrides)
    return run_compose.plan(**args)


def kinds(steps):
    return [s.kind for s in steps]


def test_every_mode_restarts_the_stack_then_runs_every_point_and_seed():
    steps = plan()
    n_runs = len(points.POINTS) * len(points.SEEDS)
    assert kinds(steps) == (["restart", "wait"] + ["replay"] * n_runs) * len(points.REUSE_MODES)


def test_the_restart_sets_the_reuse_mode_and_scale_in_the_environment_and_scales_the_workers():
    restart = next(s for s in plan(modes=("cache",)) if s.kind == "restart")
    assert restart.env == {"RD_REUSE_MODE": "cache", "RD_TIME_SCALE": "0.1"}
    assert restart.argv[:2] == ["docker", "compose"]
    assert "--force-recreate" in restart.argv and "worker=4" in restart.argv
    assert run_compose.OVERRIDE.name in " ".join(restart.argv)  # the override that passes the mode to the services


def test_a_replay_names_the_run_the_setting_the_seed_the_workload_and_the_output():
    step = next(s for s in plan(modes=("cache_merge",), names=["merge"], seeds=(1,)) if s.kind == "replay")
    argv = step.argv
    assert argv[:3] == ["python", "-m", "harness.replay"]
    assert argv[3] == str(Path("experiments/e2/workloads/merge-seed1.json"))
    flag = lambda name: argv[argv.index(name) + 1]
    assert flag("--run-id") == "e2-merge-cache_merge-s1"
    assert flag("--setting") == points.label("merge", "cache_merge")  # the same label as the simulator rows
    assert (flag("--seed"), flag("--scale"), flag("--out")) == ("1", "0.1", str(OUT))


def test_runs_already_in_the_csv_are_skipped_so_an_interrupted_session_can_resume():
    done = {"e2-base-none-s0", "e2-base-none-s1", "e2-wide-cache-s2"}
    steps = plan(done=done)
    ids = [s.argv[s.argv.index("--run-id") + 1] for s in steps if s.kind == "replay"]
    assert not (done & set(ids))
    assert len(ids) == len(points.REUSE_MODES) * len(points.POINTS) * len(points.SEEDS) - len(done)


def test_a_mode_with_nothing_left_to_run_is_not_restarted():
    done = {f"e2-{n}-none-s{s}" for n in points.POINTS for s in points.SEEDS}
    steps = plan(done=done)
    assert not any(s.kind == "restart" and s.env["RD_REUSE_MODE"] == "none" for s in steps)
    assert sum(s.kind == "restart" for s in steps) == 2


def test_modes_points_and_seeds_can_be_narrowed():
    steps = plan(modes=("none",), names=["base"], seeds=(0,))
    assert kinds(steps) == ["restart", "wait", "replay"]


def test_an_unknown_point_or_mode_is_an_error():
    with pytest.raises(ValueError, match="unknown point"):
        plan(names=["nope"])
    with pytest.raises(ValueError, match="unknown reuse mode"):
        plan(modes=("everything",))


def test_finished_run_ids_are_read_from_the_output_csv(tmp_path):
    assert run_compose.finished_run_ids(tmp_path / "missing.csv") == set()
    path = tmp_path / "out.csv"
    path.write_text("run_id,setting,seed\ne2-base-none-s0,x,0\ne2-base-none-s1,x,1\n")
    assert run_compose.finished_run_ids(path) == {"e2-base-none-s0", "e2-base-none-s1"}


def test_the_override_file_passes_the_mode_scale_and_run_id_to_every_service_that_needs_them():
    text = run_compose.OVERRIDE.read_text()
    for service in ("api:", "worker:", "gateway:", "provider:"):
        assert service in text
    for variable in ("RD_REUSE_MODE", "RD_TIME_SCALE"):
        assert f"${{{variable}" in text  # taken from the environment the driver sets, so no env file is rewritten


def test_a_dry_run_prints_the_commands_and_runs_nothing(capsys, tmp_path):
    code = run_compose.main(["--dry-run", "--modes", "none", "--points", "base", "--seeds", "0", "--out",
                             str(tmp_path / "o.csv")])
    shown = capsys.readouterr().out
    assert code == 0 and "docker compose" in shown and "harness.replay" in shown and "RD_REUSE_MODE=none" in shown
    assert not (tmp_path / "o.csv").exists()


def test_the_default_output_is_in_results_deployed_and_dated():
    assert run_compose.DEFAULT_OUT.parent.name == "deployed" and "2026" in run_compose.DEFAULT_OUT.name
