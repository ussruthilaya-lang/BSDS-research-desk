# Project management

How we moved from the first design to the final system, who built what, and what went wrong on the way.
The dated, item-by-item record is [`LOG.md`](LOG.md); this page is the summary.

## 1. From the first design to the final state

| | First design (v1, 11/19) | Final system (v2) |
|---|---|---|
| Scenario | Support-style flow: a student question becomes a few searches | **Deep research**: one question, N parallel subagent tasks, k searches each |
| Idea | Share search results: cache and merge identical in-flight searches | Five fixes under one shared budget: cache, merging, paced gateway with admission, deadline-aware gather, task leases |
| Experiments | Workers against a fixed budget; none vs cache vs cache + merge; optional gateway failover | E1 admission, E2 reuse, E3 gather (simulator only), E4 leases, E5 which queue binds |
| Agents | Not decided | Scripted in every measured run (repeatable); real Claude agents only in the demo, over MCP |
| Where it runs | Not decided | Simulator for sweeps, Docker Compose, a few AWS points |

What drove the change: the first design had one search per question, so there was no fan-out and no deadline
problem. On 11/22 we moved to deep research and wrote the **contract first** (`docs/contracts.md`,
`src/researchdesk/contracts.py`): one document names every endpoint, key, event and metric, and a contract change is one
PR approved by all three owners. On 12/1 the TA asked us to build admission control earlier, test jobs with several
subagents, and check lease timing at real speed; plan v2 (`docs/PLAN.md`) took all three.

## 2. Who did what

| Person | Lane | Leads |
|---|---|---|
| Sruthilaya | Job model, subagent runner, cache and merge, gather | E2, E3; E2 on AWS |
| Satyaa | Contract, provider simulator, gateway, admission, leases, MCP server, demo | E4 |
| Muskan | Job API, workers, Compose, replay harness, observability, live control room, AWS | E1, simulator-against-deployed check |

Task lists with task IDs (S, T, M) are in [`docs/handoff/`](../handoff/). Contract reviews, merge reviews and the
final report sections were shared across all three.

What the repository records (GitHub, 93 merged pull requests, 2026-12-14):

| Person | PRs authored and merged | Reviews of others' PRs on GitHub | AWS runs on their own Learner Lab |
|---|---|---|---|
| Sruthilaya (`ussruthilaya-lang`) | 24 | 0 recorded | E2 on AWS: 6 runs, plus the pacing-gap measurement |
| Satyaa (`1AlgoRythm`) | 41 | 5 (all approvals) | E4 on AWS: 2 runs at real speed, 9 minutes |
| Muskan (`Muskaannjain`) | 28 | 28 (26 approvals) | E1 on AWS: 6 runs (backlog rule), plus the 9 runs of 12/9; the public demo stack, 56 minutes |

The repository has about 7,500 lines of source (`src/`, `prototype/`, `harness/`, `experiments/`, `deploy/`) and
about 7,500 lines of tests in 64 files (about 750 tests). Commit counts per person are not reliable, because commits
appear under several identities (including a placeholder `t <t@t>`). Review counts above are only what GitHub
recorded; reviews done in the group chat or in person are not in them.

## 3. How we worked

- One GitHub issue per task and one branch per task named `name/short-topic`. Every change goes through a pull request, and CI
  runs the full suite on it. Review was not as consistent as we planned: **31 of the 93 merged PRs have a recorded review
  by another person, and 62 do not**: 47 of those 62 were merged by their own author and 15 by a teammate. Service code
  (PRs that touch `src/researchdesk/`) was reviewed a little more often than the rest, 9 of 21 against 22 of 72, which is
  still low: 12 service-code PRs have no recorded review. The contract rule held: contract changes went through all three
  owners. Review was the weakest part of our process, and it got thinner as the deadline came closer.
- Tests first, and the suite stays green (about 750 tests, run by CI on every PR).
- The provider's violation counters must read 0 in every run. A non-zero count is a bug, not a result.
- Every state change emits an event, so the live control room shows what the services did.
- Decisions and problems go in `LOG.md` with a date and a name.

## 4. Timeline: planned and actual

| Target (from the plan) | Planned | Actual |
|---|---|---|
| Contract and handoff files | 11/22 | 11/22 (v1.1 and v1.2 followed on 11/22 and 11/25) |
| Admission control in the simulator | 12/3 (after the TA feedback) | 12/9 |
| Service parts: provider, gateway, Job API, workers, leases | before the experiments | 12/5 to 12/9, merged in a stack of PRs |
| Build finished, every experiment run | Sun 12/6 | Sun 12/13 evening (EST): the deployed and AWS runs slipped by about a week |
| Every deliverable ready | Fri 12/11 | Mon 12/14, early morning: the demo stack ran from 12:19 to 1:15 am EST (events from 12:20 to 1:03 am) and the last PRs merged at about 1:20 am |
| Final deliverables | Mon 12/14, 12:00 pm | Mon 12/14, 12:00 pm |

The slip came from the deployed experiments: the AWS stack and the three separate lab accounts took longer than the
simulator work, and several results needed a second run (see below).

## 5. Problems met, and what we did

| Problem | What happened | What we did |
|---|---|---|
| Admission rule rejected nothing | The contract's first rule (job calls plus gateway queue depth) rejected 0 jobs in 72 simulator runs, because the queue that grows is in front of the workers | Changed the rule to count the calls admitted jobs still owe (contract wording change, all three approved) |
| Provider calls started too early | About 1 call in 20 started under the 3 s gap against the real provider | The gateway now paces by the provider's reported start, not our send time |
| Stale Docker images | The first E1 run with "admission on" equalled "off" because the images pre-dated the new rule | Rebuilt, reran both arms on one build, logged the correction |
| Simulator and deployed disagreed | E2's no-reuse points were 26% and 30% low | Measured the real call gap: 3.15 s at 0.1x time, 3.015 s at real speed (a fixed per-call overhead). One seed is still unexplained and is reported as such |
| Dropped connections on AWS | Two E2 runs failed on POST /jobs | The harness retries a dropped connection once |
| A flaky gateway test | A timing test with 5 real ms of slack failed on slow CI runners | Widened the slack (PR #101) |
| Three people, three AWS lab accounts | Credits and sessions are per person | Each of us ran our own AWS points and logged them |
| Stale images hid a missing feature | `experiments/e1/run_compose.py` does not rebuild images, so the E1 1 and 2 worker runs on 12/13 used the build of 12/9. Admission "on" rejected 0 jobs | Found because the rejected count was 0; rebuilt, reran both arms on one build (24 runs), added a warning to the E1 README and the log |
| Claude Desktop could not be used for the demo | "Add custom connector" is disabled on a university Claude account ("Ask an organization owner") | The three of us connected through Claude Code instead (`claude mcp add --transport http`), tested through the tunnel before recording |
| Credentials looked valid but were being cancelled | After restarting the Learner Lab, `aws sts get-caller-identity` still worked but `up.sh` failed with an explicit deny (`voc-cancel-cred`) | Waited for the new session, replaced the credentials file, and checked with a call the cancellation policy blocks, not only `sts` |
| Parallel PRs conflicted | Several PRs appended rows to `LOG.md` and edited `docs/report/e2-reuse.md` at once; GitHub also flagged one PR as conflicting while a local merge was clean | Resolved by keeping both sets of rows, merged one PR through a new branch instead of editing a teammate's, and tested the merged tree before merging |
| A flaky test failed CI on `main` | The first fix (#101) left 9 real ms of slack in a gateway timing test; it failed again after a merge | Rewrote the test with 90 ms of slack (#104), 15 of 15 passes idle and under load |
| A measured number depended on a counting rule | Wasted calls on the deployed system were 13% to 61% below the simulator | Satyaa showed the simulator and the harness count a "used" call differently; the rest is reported as not measured |

## 6. Costs

- **AWS (Learner Lab credits).** Balance 8.2 before and 8.2 after the first AWS run of 12/9 (two instances, about 1.5 hours, about
  $0.15); 8.3 before and 8.3 after the E1 AWS rerun (stack up 28 minutes) and 8.3 before and 8.3 after the public demo (stack up
  56 minutes). The lab page may lag, so these are balances read, not exact costs. Satyaa's E4 stack ran 9 minutes and his lab
  showed $29.8 of $50 used before and after. The cost estimate of about $0.10 an hour for the two instances is from public
  prices and was not checked against a bill.
- **Review time.** The main cost we expected in HW9. It showed up as late-night merge sessions rather than as a delay in any one task.
- **Subscription and token spending.** Not measured. HW9 said we would log it; we did not, and this page does not guess.
- **CI.** The GitHub Actions suite (about 750 tests) runs on every PR.

## 7. How we used AI, and how we checked it

- A shared `CLAUDE.md` at the repository root holds the rules every Claude Code session loads (tests first, the contract is the source of
  truth, decisions go in the log). On 11/22 the handoff files were tested with three dry-run Claude sessions, one per person, and their
  findings were fixed before review (`LOG.md`).
- Claude Code was used for coding, for running the experiment drivers, and for reviewing PRs. Every measured number was checked against
  the CSV it came from, and `tests/test_report_numbers*.py` fail if a number in a report no longer matches its CSV.
- Measured runs use scripted agents so that they repeat exactly. A real Claude agent appears only in the demo, through the MCP service.
- What went wrong with AI-assisted work: results that looked right but were not (the stale-image run, the merge-below-cache guess that a test
  disproved, a wrong caveat in the demo note that Sruthilaya corrected from the event stream). Each was caught by comparing with the data.

## 8. What we would do differently

- Rebuild images inside the experiment driver, or print the image build date in every result row.
- Plan the deployed runs for the days right after the services merge; the services landed on 12/9 instead of 12/5, and the deployed runs followed them.
- Require a recorded review on every PR that changes service code or a result, and give results PRs a reviewer who reads the CSV.
- Start the report and the demo script before the last experiment, not after it.
- Put one AWS stack and one person in charge of the whole measured set from the start, so every run shares one laptop and one build.

## 9. Where the evidence is

- Planning: [`docs/PLAN.md`](../PLAN.md), [`docs/handoff/`](../handoff/), [`docs/contracts.md`](../contracts.md)
- Decisions and problems, dated: [`LOG.md`](LOG.md)
- Tasks, reviews and history: the repository's GitHub issues, pull requests and commit history
- Results and reports: [`docs/final-report/`](../final-report/), [`docs/report/`](../report/), [`results/`](../../results/)
