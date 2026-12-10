"""The pure parts of the E1 Compose driver (the Docker part is run by hand)."""
import json

from experiments.e1 import run_compose as rc
from researchdesk import contracts as c


def test_point_env_switches_admission_and_pins_the_run():
    on = rc.point_env(admission=True, scale=0.1, seed=2, run_id="r")
    off = rc.point_env(admission=False, scale=0.1, seed=2, run_id="r")
    assert (on["RD_ADMISSION"], off["RD_ADMISSION"]) == ("on", "off")
    assert on["RD_REUSE_MODE"] == "none" and on["RD_SEED"] == "2" and on["RD_RUN_ID"] == "r"


def test_setting_label_matches_the_simulator_sweep():
    import exp1_admission  # prototype/ is on the path through tests/conftest.py

    labels = dict(exp1_admission.settings(workers=(4,), rates=(2.5,), admission=("off", "on")))
    assert rc.setting_label(4, 2.5, False) in labels and rc.setting_label(4, 2.5, True) in labels


def test_workload_has_only_jobs_inside_the_window_and_round_trips():
    wl = c.WorkloadFile.from_json(rc.build_workload(6, seed=1))
    assert wl.jobs and all(j.arrival_s < rc.DURATION_S for j in wl.jobs)
    assert all(len(j.plan) == rc.N_SUBAGENTS and all(len(p.queries) == rc.K for p in j.plan) for j in wl.jobs)
    assert json.loads(rc.build_workload(6, seed=1)) == json.loads(rc.build_workload(6, seed=1))  # seeded
    assert wl.params["duration_s"] == rc.DURATION_S
