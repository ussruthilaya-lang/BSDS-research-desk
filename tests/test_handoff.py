"""Keeps docs/handoff/*.md consistent with docs/contracts.md and with each other."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = (ROOT / "docs" / "contracts.md").read_text()
PEOPLE = ("sruthilaya", "satyaa", "muskan")
HANDOFFS = {p: (ROOT / "docs" / "handoff" / f"{p}.md").read_text() for p in PEOPLE}
TASK_ROW = re.compile(r"^\| ([STM]\d+[a-z]?) \| (.+)$", re.M)
FILE_SUFFIXES = (".py", ".md", ".csv", ".yml", ".yaml", ".json", ".toml", ".env")


def task_rows(text: str) -> dict[str, list[str]]:
    rows = {}
    for task_id, rest in TASK_ROW.findall(text):
        rows[task_id] = [cell.strip() for cell in rest.rstrip("|").split(" | ")]
    return rows


ALL_TASKS = {tid: (person, cells) for person, text in HANDOFFS.items() for tid, cells in task_rows(text).items()}


def test_task_ids_unique_across_handoffs():
    seen = {}
    for person, text in HANDOFFS.items():
        for tid in task_rows(text):
            assert tid not in seen, f"{tid} appears in {seen.get(tid)} and {person}"
            seen[tid] = person


@pytest.mark.parametrize("task_id", sorted(ALL_TASKS))
def test_every_task_has_target_and_done_when(task_id):
    person, cells = ALL_TASKS[task_id]
    assert len(cells) == 4, f"{person} {task_id}: expected Task | Files | Target | Done when"
    task, files, target, done_when = cells
    assert target and target != "—", f"{person} {task_id}: no target"
    assert done_when and done_when != "—", f"{person} {task_id}: no done-when"


def test_task_ids_in_need_tables_exist():
    for person, text in HANDOFFS.items():
        need = text.split("## What you need from the others", 1)[1].split("\n## ", 1)[0]
        for tid in re.findall(r"\(([STM]\d+[a-z]?)(?:,|\))", need) + re.findall(r", ([STM]\d+[a-z]?)\)", need):
            assert tid in ALL_TASKS, f"{person}: needs unknown task {tid}"


DATED_DOCS = [ROOT / "CLAUDE.md", ROOT / "docs" / "contracts.md", ROOT / "docs" / "handoff" / "README.md",
              ROOT / "docs" / "PLAN.md", *[ROOT / "docs" / "handoff" / f"{p}.md" for p in PEOPLE]]


@pytest.mark.parametrize("path", DATED_DOCS, ids=lambda p: p.name)
def test_weekdays_match_the_2026_calendar(path):
    import datetime as dt

    wrong = []
    for day, month, dom in re.findall(r"\b(Mon|Tue|Wed|Thu|Fri|Sat|Sun) (\d{1,2})/(\d{1,2})\b", path.read_text()):
        actual = dt.date(2026, int(month), int(dom)).strftime("%a")
        if actual != day:
            wrong.append(f"{day} {month}/{dom} is a {actual}")
    assert not wrong, wrong


def contract_like_tokens(text: str):
    for token in re.findall(r"`([^`]+)`", text):
        token = token.strip()
        if token.endswith(FILE_SUFFIXES) or "/" in token.split(" ")[0] and not token.startswith(("GET ", "POST ")):
            continue
        if token.startswith(("rd:", "rd_", "RD_", "GET /", "POST /")):
            yield token
        elif re.fullmatch(r"[a-z]+\.([a-z_]+|\*)", token):
            yield token


@pytest.mark.parametrize("person", PEOPLE)
def test_handoff_names_exist_in_contract(person):
    missing = []
    for token in contract_like_tokens(HANDOFFS[person]):
        probe = token.split("...")[0].split("=")[0].rstrip(":").rstrip("*")  # "RD_X=8" -> "RD_X"  # "gateway.*" -> "gateway.", "rd_gateway_*" -> "rd_gateway_"
        if probe not in CONTRACT:
            missing.append(token)
    assert not missing, f"{person}.md names things the contract does not define: {missing}"


# ---------------------------------------- the plan after the TA's feedback (2026-12-01) ----

PLAN = (ROOT / "docs" / "PLAN.md").read_text(encoding="utf-8")
HUB = (ROOT / "docs" / "handoff" / "README.md").read_text(encoding="utf-8")


def test_plan_md_is_the_current_plan_and_no_longer_marked_superseded():
    assert "Superseded" not in PLAN.split("## 1.", 1)[0]
    for experiment in ("E1", "E2", "E3", "E4"):
        assert experiment in PLAN


def test_plan_md_only_names_tasks_that_exist_in_the_handoff_files():
    named = set(re.findall(r"\b([STM]\d+[a-z]?)\b", PLAN))
    assert named, "the plan should point at its tasks"
    assert named <= set(ALL_TASKS), f"unknown tasks in docs/PLAN.md: {sorted(named - set(ALL_TASKS))}"


def test_the_ta_feedback_is_recorded_in_the_hub_the_plan_and_a_new_task():
    assert "S11" in ALL_TASKS and ALL_TASKS["S11"][0] == "sruthilaya"
    _task, _files, target, done_when = ALL_TASKS["S11"][1]
    assert "Thu 12/3" in target and "rejected" in done_when
    assert "Changes after the TA" in HUB and "S11" in HUB
    assert "S11" in PLAN and "admission" in PLAN.lower()


def test_the_build_order_puts_the_services_and_the_measurements_before_the_demo():
    order = HUB.split("## The order things fit together", 1)[1].split("\n## ", 1)[0]
    assert order.index("**Services**") < order.index("**Measured:**") < order.index("MCP")
