"""E4 on EC2 (task T8): the commands and the plumbing. Nothing here touches AWS, ssh or a network; `Stack` runs in
dry-run mode or against a recorded `ssh` call."""
import re
import subprocess

import pytest

from experiments.e4 import aws
from experiments.e4.run import Target, point_env, victim_container

STATE = {"PROVIDER_PUB": "1.1.1.1", "PROVIDER_PRIV": "10.0.0.5", "APP_PUB": "2.2.2.2", "APP_PRIV": "10.0.0.6",
         "REGION": "us-east-1", "SG": "sg-1", "PROVIDER_ID": "i-1", "APP_ID": "i-2"}


def point(leases=True, lease_ms=10_000):
    return point_env(leases=leases, lease_ms=lease_ms, scale=0.1, seed=1, run_id="e4aws-on-10000-s1")


def dry_stack():
    return aws.Stack(STATE, "KEY.pem", dry_run=True)


# ------------------------------------------------------------ state file ---


def test_read_state_parses_up_sh_output(tmp_path):
    f = tmp_path / ".state"
    f.write_text("\n".join(f"{k}={v}" for k, v in STATE.items()) + "\n")
    assert aws.read_state(f)["APP_PRIV"] == "10.0.0.6"


def test_a_missing_or_unfinished_state_stops_the_run(tmp_path):
    with pytest.raises(SystemExit, match="deploy/up.sh"):
        aws.read_state(tmp_path / "none")
    f = tmp_path / ".state"
    f.write_text("REGION=us-east-1\nSG=sg-1\nPROVIDER_ID=i-1\nAPP_ID=i-2\n")  # up.sh died before the addresses
    with pytest.raises(SystemExit, match="did not finish"):
        aws.read_state(f)


# ------------------------------------------------------------ commands ---


def test_ssh_uses_the_key_the_ec2_user_and_the_same_options_as_up_sh():
    cmd = aws.ssh_command("lab.pem", "2.2.2.2", "ls")
    assert cmd[:3] == ["ssh", "-i", "lab.pem"] and cmd[-2:] == ["ec2-user@2.2.2.2", "ls"]
    assert "StrictHostKeyChecking=no" in cmd and "ConnectTimeout=10" in cmd


def test_each_override_holds_the_points_settings_and_the_other_machines_private_address():
    s = dry_stack()
    s.start_point(point(leases=True, lease_ms=10_000), workers=4)
    by_host = {w: [cmd for h, cmd in s.commands if h == w] for w in ("provider", "app")}
    provider_yaml, app_yaml = by_host["provider"][0], by_host["app"][0]
    assert 'RD_REDIS_URL: "redis://10.0.0.6:6379/0"' in provider_yaml  # the provider reaches redis on the app instance
    assert "RD_PROVIDER_URL" not in provider_yaml
    assert app_yaml.count('RD_PROVIDER_URL: "http://10.0.0.5:8001"') == 4  # api, gateway, board, worker
    for y in (provider_yaml, app_yaml):
        assert 'RD_LEASES: "on"' in y and 'RD_LEASE_MS: "10000"' in y and 'RD_TIME_SCALE: "0.1"' in y
        assert 'RD_REUSE_MODE: "none"' in y and 'RD_RUN_ID: "e4aws-on-10000-s1"' in y
    assert re.search(r"^  provider:$", provider_yaml, re.M) and not re.search(r"^  api:$", provider_yaml, re.M)


def test_leases_off_is_written_as_off():
    s = dry_stack()
    s.start_point(point(leases=False), workers=4)
    assert all('RD_LEASES: "off"' in cmd for _h, cmd in s.commands if "RD_LEASES" in cmd)


def test_both_machines_are_wiped_first_and_the_app_instance_comes_up_before_the_provider():
    s = dry_stack()
    s.start_point(point(), workers=3)
    ups = [(h, cmd) for h, cmd in s.commands if " up " in cmd]
    assert [h for h, _ in ups] == ["app", "provider"]  # the provider writes rd:corpus_version to redis at start-up
    first_up = s.commands.index(ups[0])
    assert sum("down -v" in cmd for _h, cmd in s.commands[:first_up]) == 2  # both wiped before anything starts
    app_up = ups[0][1]
    assert "--scale worker=3" in app_up and "--force-recreate" in app_up and "--build" not in app_up
    assert app_up.endswith("redis api gateway worker")
    assert "--no-deps provider" in ups[1][1]


def test_a_dry_run_runs_nothing_and_no_command_calls_aws():
    s = dry_stack()
    s.start_point(point(), workers=4)
    assert s.ssh("app", "anything") == ""  # recorded, not run
    assert not any(re.search(r"\baws\b ec2|\baws ssm\b|terminate|run-instances", cmd) for _h, cmd in s.commands)


# ------------------------------------------------------------ the kill ---


def run_stub(monkeypatch, stdout="", seen=None):
    def fake(cmd, **kw):
        if seen is not None:
            seen.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, stdout=stdout, stderr="")

    monkeypatch.setattr(aws.subprocess, "run", fake)


def test_worker_containers_are_listed_on_the_app_instance(monkeypatch):
    seen = []
    run_stub(monkeypatch, stdout="aaaaaaaaaaaa1111\nbbbbbbbbbbbb2222\n", seen=seen)
    s = aws.Stack(STATE, "KEY.pem")
    ids = s.worker_containers()
    assert ids == ["aaaaaaaaaaaa1111", "bbbbbbbbbbbb2222"]
    assert seen[0][-2] == "ec2-user@2.2.2.2" and "ps -q worker" in seen[0][-1]
    assert victim_container(ids, "bbbbbbbbbbbb-7") == "bbbbbbbbbbbb2222"  # a worker id is {hostname}-{pid}


def test_the_kill_time_comes_from_the_instance_clock_not_from_the_ssh_round_trip(monkeypatch):
    seen = []
    run_stub(monkeypatch, stdout="1796870123456\n", seen=seen)
    killed_at = aws.Stack(STATE, "KEY.pem").kill("abc123")
    remote = seen[0][-1]
    assert killed_at == 1796870123456
    assert remote.startswith("sudo docker kill abc123") and remote.endswith("&& date +%s%3N")


def test_an_unreadable_kill_time_falls_back_to_none(monkeypatch):
    run_stub(monkeypatch, stdout="oops")
    assert aws.Stack(STATE, "KEY.pem").kill("abc123") is None


def test_a_container_id_cannot_inject_a_command(monkeypatch):
    seen = []
    run_stub(monkeypatch, stdout="1\n", seen=seen)
    aws.Stack(STATE, "KEY.pem").kill("x; sudo rm -rf /")
    assert "'x; sudo rm -rf /'" in seen[0][-1]  # quoted, so the shell sees one word


def test_the_target_points_at_the_public_addresses_and_is_labelled_aws():
    t = aws.Stack(STATE, "KEY.pem").target()
    assert isinstance(t, Target) and t.where == "aws"
    assert (t.api, t.provider, t.redis_url) == ("http://2.2.2.2:8000", "http://1.1.1.1:8001", "redis://2.2.2.2:6379/0")


# ------------------------------------------------------------ the CLI ---


def test_the_cli_dry_run_prints_the_commands_and_stops(tmp_path, capsys):
    f = tmp_path / ".state"
    f.write_text("\n".join(f"{k}={v}" for k, v in STATE.items()) + "\n")
    aws.main(["--out", str(tmp_path / "o.csv"), "--state", str(f), "--leases", "on", "--lease-ms", "5000", "--dry-run"])
    out = capsys.readouterr().out
    assert "[app]" in out and "[provider]" in out and "docker kill" in out and 'RD_LEASE_MS: "5000"' in out
    assert not (tmp_path / "o.csv").exists()


def test_the_cli_needs_a_key_file_unless_it_is_a_dry_run(tmp_path, monkeypatch):
    f = tmp_path / ".state"
    f.write_text("\n".join(f"{k}={v}" for k, v in STATE.items()) + "\n")
    monkeypatch.delenv("RD_KEY_FILE", raising=False)
    with pytest.raises(SystemExit, match="RD_KEY_FILE"):
        aws.main(["--out", str(tmp_path / "o.csv"), "--state", str(f)])
