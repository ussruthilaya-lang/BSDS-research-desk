"""The driver that runs the Experiment 2 points on the deployed system (task S9).

Only the planning is tested; running it needs Docker. Every run gets a fresh stack, so a warm cache never carries
over from one run to the next.
"""
import sys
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


def test_every_run_gets_a_fresh_stack_and_the_last_one_is_taken_down():
    steps = plan()
    n_runs = len(points.REUSE_MODES) * len(points.POINTS) * len(points.SEEDS)
    assert kinds(steps) == ["down", "restart", "wait", "replay"] * n_runs + ["down"]


def test_the_restart_sets_the_mode_scale_run_id_and_seed_and_scales_the_workers():
    restart = next(s for s in plan(modes=("cache",), names=["merge"], seeds=(2,)) if s.kind == "restart")
    assert restart.env == {"RD_REUSE_MODE": "cache", "RD_TIME_SCALE": "0.1", "RD_RUN_ID": "e2-merge-cache-s2",
                           "RD_SEED": "2",
                           "RD_ADMISSION": "off"}  # the contract default is on; E2 is about reuse, not admission
    argv = restart.argv
    assert argv[:2] == ["docker", "compose"] and argv[argv.index("-p") + 1] == run_compose.PROJECT
    assert "worker=4" in argv and "--force-recreate" in argv
    assert run_compose.OVERRIDE.name in " ".join(argv)  # the override that passes the settings to the services
    assert argv[-5:] == ["redis", "api", "provider", "gateway", "worker"]  # no mcp, board, prometheus or grafana


def test_the_down_step_removes_the_volumes_so_no_cache_survives():
    down = next(s for s in plan(modes=("none",), names=["base"], seeds=(0,)) if s.kind == "down")
    assert down.argv[:2] == ["docker", "compose"] and down.argv[-2:] == ["down", "-v"]


def test_a_replay_names_the_run_the_setting_the_seed_the_workload_and_the_output():
    step = next(s for s in plan(modes=("cache_merge",), names=["merge"], seeds=(1,)) if s.kind == "replay")
    argv = step.argv
    assert argv[:3] == [sys.executable, "-m", "harness.replay"]  # the interpreter running the driver, not a bare python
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


def test_nothing_is_started_when_every_requested_run_is_done():
    done = {f"e2-{n}-{m}-s{s}" for n in points.POINTS for m in points.REUSE_MODES for s in points.SEEDS}
    assert plan(done=done) == []


def test_modes_points_and_seeds_can_be_narrowed():
    steps = plan(modes=("none",), names=["base"], seeds=(0,))
    assert kinds(steps) == ["down", "restart", "wait", "replay", "down"]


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
    for variable in ("RD_REUSE_MODE", "RD_TIME_SCALE", "RD_RUN_ID", "RD_SEED", "RD_ADMISSION"):
        assert f"${{{variable}" in text  # taken from the environment the driver sets, so no env file is rewritten


def test_a_dry_run_prints_the_commands_and_runs_nothing(capsys, tmp_path):
    code = run_compose.main(["--dry-run", "--modes", "none", "--points", "base", "--seeds", "0", "--out",
                             str(tmp_path / "o.csv")])
    shown = capsys.readouterr().out
    assert code == 0 and "docker compose" in shown and "harness.replay" in shown and "RD_REUSE_MODE=none" in shown
    assert not (tmp_path / "o.csv").exists()


def test_the_default_output_is_in_results_deployed_and_dated():
    assert run_compose.DEFAULT_OUT.parent.name == "deployed" and "2026" in run_compose.DEFAULT_OUT.name


def test_the_default_worker_count_is_the_simulators_16_slots_not_the_four_of_e1(capsys, tmp_path):
    run_compose.main(["--dry-run", "--modes", "none", "--points", "base", "--seeds", "0", "--out",
                      str(tmp_path / "o.csv")])
    assert "--scale worker=16" in capsys.readouterr().out
    assert points.sim_params("base", "none")["workers"] == 16
