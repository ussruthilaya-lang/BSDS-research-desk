# Research Desk

**Many AI agents, one rate-limited search budget.** Research Desk is a backend that runs *deep-research jobs*:
one question is split into N parallel subagent tasks, and each subagent runs k paper searches. All of them share
**one provider budget**, modelled on arXiv: one call in flight, call starts at least 3 s apart, so at most
**20 calls a minute for the whole system**.

> CS6650 Building Scalable Distributed Systems (Northeastern), final project, Fall 2026.
> Team: Sruthilaya Umasankari Soma Shanmuga Sundaram, Satyaa Sudarshan Guruswamy Sethuraman, Muskan Jain.

## Where to find each graded part

| Graded part | Where |
|---|---|
| **Code** | this repository. Service: `src/researchdesk/`; simulator: `prototype/`; replay harness: `harness/`; experiments: `experiments/`; tests: `tests/`; deployment: `deploy/`, `docker-compose.yml` |
| **Project management** | [`docs/project-management/README.md`](docs/project-management/README.md) (design to final state, who did what, problems), the dated decision log [`docs/project-management/LOG.md`](docs/project-management/LOG.md), per-person task lists [`docs/handoff/`](docs/handoff/), the agreed interfaces [`docs/contracts.md`](docs/contracts.md); GitHub issues and pull requests |
| **Experiments report (PDF, 5 pages)** | [`docs/final-report/Research-Desk-Experiments-Report.pdf`](docs/final-report/Research-Desk-Experiments-Report.pdf) (source: `docs/final-report/experiments-report.md`; longer per-experiment write-ups in `docs/report/`; frozen data in `results/`) |
| **Community engagement** | Piazza post: [https://piazza.com/class/mtjky38bxxi60o/post/1213](https://piazza.com/class/mtjky38bxxi60o/post/1213) |
| **Presentation slides (PDF)** | [`docs/slides/submission/Research-Desk-Presentation.pdf`](docs/slides/submission/Research-Desk-Presentation.pdf) (HTML source and `build.sh` next to it) |

## Why we built it

One research question triggers several searches, and many users at once means many agents competing for the same
search budget. Without control: bursts break the provider's limit, jobs that are already too late still spend calls
(504 of 594 calls were wasted at 6 jobs a minute), agents repeat each other's searches, and a crashed worker loses
its whole task. The question is not how many calls we can make, but **what we spend the 20 calls a minute on**.

## What we built and measured

| Fix | What it does | Experiment | Result |
|---|---|---|---|
| Paced gateway + admission | One caller to the provider; refuse jobs that cannot finish | E1 | Briefs on time 0.47 to 1.97 a minute at 6 jobs a minute; wasted calls 487 to 92 |
| Shared cache + merging | Never pay twice for the same search | E2 | 3.27 briefs a minute instead of 0.53 when searches repeat |
| Deadline-aware gather | Return a partial brief on time | E3 | No late briefs; at least as good in 18 of 18 paired runs |
| Task leases | Resume a crashed subagent from its last step | E4 | 9 of 9 killed workers recovered; 0 of 3 without leases |
| (which queue binds) | Worker slots, not the gateway queue, grow | E5 | Tasks waiting for a worker reach 46; gateway queue stays at 3 or less |

The provider counts every pacing violation. **It reads 0 in every run.** Every measured number comes from scripted
jobs (Mode A, `client=harness`); real Claude agents appear only in the demo (Mode B, through the MCP server).
Experiments run on three levels: the simulator (`prototype/`, wide sweeps in seconds), Docker Compose, and AWS.

## Architecture

The whole distributed system on one A3 sheet, drawn from `main` (`ebae5fd`, 2026-12-14). Click the image to open it full size, or see [`docs/architecture.md`](docs/architecture.md) for the colour key and limits.

[![Research Desk A3 architecture poster](docs/architecture/research-desk-architecture.jpg)](docs/architecture/research-desk-architecture.jpg)

```
jobs --> JOB API --> lead.plan --> TASK QUEUE --> WORKERS --> CACHE / MERGE --> GATEWAY --> PROVIDER
         admit? (E1)               waits for a    leases (E4)  (E2)             3 s pacing   20 calls a minute
                                   worker (E5)                                  1 in flight  violations: 0
lead.gather: wait_all | deadline_partial (E3) --> brief
```

The MCP server is a thin public wrapper over the Job API (`/mcp/u/HANDLE`, per-user quotas) used for the live demo.
Every name, endpoint, Redis key, event and metric is defined once in [`docs/contracts.md`](docs/contracts.md) and
`src/researchdesk/contracts.py`.

## Run it

```bash
pip install -e ".[dev]"            # Python 3.11 or newer
python -m pytest -q                # all tests (a few need Docker or are skipped)
python prototype/exp1.py           # Experiment 1 on the simulator; writes results/prototype/
docker compose up --build          # the whole stack on one machine (provider, gateway, Redis, API, workers)
deploy/up.sh                       # the same stack on two AWS EC2 instances (see deploy/README.md)
```

The exact commands for the deployed experiments are in `experiments/e1/README.md` and `experiments/e2/README.md`;
E4's are in `docs/report/e4-leases.md` and `docs/demo.md`. The simulator experiments are the `prototype/exp*.py`
scripts. The frozen result files in
`results/` are checked against the report by `tests/test_report_numbers*.py`.

## Repository layout

| Path | Purpose |
|---|---|
| `src/researchdesk/` | service code: workflow (runner, lead, leases), gateway, provider simulator, Job API, MCP server, metrics |
| `prototype/` | discrete-event simulator and the simulator experiments |
| `harness/` | replay harness: posts scripted jobs and writes the result rows |
| `experiments/` | deployed experiments (Compose and AWS) and comparison scripts |
| `results/` | frozen CSVs: `prototype/`, `e1/`, `deployed/`, `e4/` |
| `deploy/`, `docker-compose.yml`, `config/` | AWS scripts, Compose stack, shared settings |
| `docs/` | contract, plan, handoff files, reports, slides, demo script, decision log |
| `tests/` | unit and integration tests (about 750) |

`CLAUDE.md` holds the working rules the three of us gave our Claude Code sessions (use the contract, keep the tests
green, stay in your lane). It is not needed to run or read the project.
