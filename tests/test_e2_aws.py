"""E2 on the EC2 stack (task S9): the driver over ssh, built on the E4 driver's Stack. It makes no AWS call and
starts nothing here: --dry-run prints the commands, and these tests read them."""
import sys
from pathlib import Path

import pytest

from experiments.e2 import aws, points

STATE = "PROVIDER_PUB=1.1.1.1\nPROVIDER_PRIV=10.0.0.1\nAPP_PUB=2.2.2.2\nAPP_PRIV=10.0.0.2\n"


@pytest.fixture
def state_file(tmp_path):
    path = tmp_path / ".state"
    path.write_text(STATE)
    return path


def test_the_environment_of_a_run_is_the_local_drivers(state_file):
    env = aws.point_env("cache", 0.1, 2, "e2-merge-cache-s2")
    assert env == {"RD_REUSE_MODE": "cache", "RD_TIME_SCALE": "0.1", "RD_RUN_ID": "e2-merge-cache-s2",
                   "RD_SEED": "2", "RD_ADMISSION": "off"}


def test_runs_already_in_the_csv_are_skipped_and_the_rest_are_in_order():
    done = {"e2-base-cache-s0"}
    runs = aws.plan("out.csv", ("cache", "cache_merge"), ["base", "merge"], (0,), done)
    assert "e2-base-cache-s0" not in [r[0] for r in runs] and len(runs) == 3


def test_an_unknown_point_or_mode_is_an_error():
    with pytest.raises(ValueError, match="unknown point"):
        aws.plan("o.csv", ("cache",), ["nope"], (0,), set())
    with pytest.raises(ValueError, match="unknown reuse mode"):
        aws.plan("o.csv", ("everything",), ["base"], (0,), set())


def test_a_dry_run_prints_the_ssh_commands_for_the_first_run_and_runs_nothing(capsys, state_file, tmp_path, monkeypatch):
    monkeypatch.setenv("RD_KEY_FILE", "/k.pem")
    code = aws.main(["--dry-run", "--state", str(state_file), "--modes", "cache_merge", "--points", "merge",
                     "--seeds", "1", "--out", str(tmp_path / "o.csv")])
    shown = capsys.readouterr().out
    assert code == 0 and not (tmp_path / "o.csv").exists()
    assert "RD_REUSE_MODE" in shown and "cache_merge" in shown and "RD_ADMISSION" in shown
    assert "--scale worker=16" in shown  # the simulator's 16 worker slots, set before every restart
    assert "[app]" in shown and "[provider]" in shown  # commands for both instances
    assert "down -v" in shown  # a clean stack for every run
    assert "RD_PROVIDER_URL" in shown and "http://10.0.0.1:8001" in shown  # the private address of the provider


def test_the_replay_goes_to_the_app_instance_and_names_the_run(state_file):
    stack = aws.Stack(aws.read_state(state_file), "/k.pem", dry_run=True)
    argv = aws.replay_argv(stack, "merge", "cache", 2, "e2-merge-cache-s2", Path("out.csv"), 0.1, Path("wl"))
    assert argv[:3] == [sys.executable, "-m", "harness.replay"] and argv[3] == str(Path("wl/merge-seed2.json"))
    flag = lambda name: argv[argv.index(name) + 1]
    assert flag("--run-id") == "e2-merge-cache-s2" and flag("--setting") == points.label("merge", "cache")
    assert flag("--api") == "http://2.2.2.2:8000" and flag("--provider") == "http://1.1.1.1:8001"
    assert flag("--redis") == "redis://2.2.2.2:6379/0"


def test_without_a_state_file_it_stops_with_a_clear_message(tmp_path):
    with pytest.raises(SystemExit, match="deploy/up.sh"):
        aws.read_state(tmp_path / "missing")
