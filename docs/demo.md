# Demo and lab-session plan (tasks T13 and T8, Satyaa)

Written 2026-12-13 for the Mon 12/14 deadline. Times in the lab plan are `__` in the team message; fill them in
when Muskan sets the session. The scenes and the E4 commands below do not depend on the time.

## 1. What the video must show

From the plan (T13): two users on two laptops, a finished brief, at least one merged call, a `user_quota` drop for
the flooding handle only, and violations at 0 in the control room. Never record during a measured run.

## 2. E4 on AWS: exactly what Muskan runs

Why Muskan: the security group accepts connections only from her laptop, so only her laptop can reach ssh, the API,
the provider and Redis. The driver is `experiments/e4/aws.py` (#81, on `main`). It makes no AWS call; it reads the
addresses that `deploy/up.sh` wrote to `deploy/.state`.

Settings and why:

| Setting | Value | Why |
|---|---|---|
| Leases | `off`, then `on` | Same two arms as the Compose runs |
| Lease length | 10000 ms (only for `on`) | The middle length of the Compose runs |
| Seeds | 1 each (`--seeds 0`) | Time and credits; Compose has 3 |
| Time scale | `--scale 1.0` | The ssh round trip to `docker kill` is real time. At 0.1 it would count as ten times as long in simulated seconds. Compose at 1.0 matched 0.1 (#68) |
| Job | 3 subagents of 6 steps, 4 workers (the defaults) | Same as the Compose runs |
| Public service | **off** (no `RD_PUBLIC`) | Per-user quotas (8 calls a minute) must not touch a measured run |

Commands, from the repository root on Muskan's laptop, after `deploy/up.sh` printed the addresses and with nothing
else running on the stack:

```
git checkout main && git pull
pip install -e ".[dev]"
export RD_KEY_FILE=<path to the lab .pem>

# 1. Read the ssh commands first; this runs nothing
python -m experiments.e4.aws --out results/e4/e4_aws_<date>.csv --leases on --lease-ms 10000 --seeds 0 --scale 1.0 --dry-run

# 2. The two points
python -m experiments.e4.aws --out results/e4/e4_aws_<date>.csv --leases off --seeds 0 --scale 1.0
python -m experiments.e4.aws --out results/e4/e4_aws_<date>.csv --leases on --lease-ms 10000 --seeds 0 --scale 1.0
```

Checked on 2026-12-13 with a stand-in `deploy/.state` and key file: the flags above are accepted and `--dry-run`
prints the override files and `docker compose` commands for both instances. Run for real on 2026-12-13 from Satyaa's own
Learner Lab (results in `results/e4/e4_aws_2026-12-13.csv`), so this section is now only needed for a rerun.

Expect about 3 minutes of waiting after each kill (the driver waits two leases, the subagent again, and 20 s), plus the
stack restart, so about 10 minutes for both points.

**What Satyaa checks in the CSV** (the columns are the same as `results/e4/e4_realspeed_2026-12-09.csv`):

- `leases=off`: `recovered` False, `subagents_done` 2, `job_status` admitted, `upstream_calls` 14 or 15.
- `leases=on`: `recovered` True, `subagents_done` 3, `job_status` on_time, `upstream_calls` 18, `duplicate_calls` 0,
  `false_takeovers` 0.
- `violations` 0 in both rows.
- `detection_s` for a 10 s lease near the Compose median (8.2 s at real speed). A value far from that means the ssh
  kill added delay; say so in the report rather than hiding it.

The AWS run happened on 2026-12-13; its table is in `docs/report/e4-leases.md` (Table 2).

## 3. Connector check (Satyaa, first, before the others connect)

**Decision, 2026-12-14: the demo runs in Claude Code, not Claude Desktop.** On Satyaa's Northeastern account, "Add custom
connector" in Claude is disabled ("Ask an organization owner to add this for your team"), checked on claude.ai the same
night. Teammates on university seats would see the same. Everyone adds the server in Claude Code instead:
`claude mcp add --transport http researchdesk <address>/mcp/u/<handle>` in an empty folder, then
`claude --allowedTools "mcp__researchdesk__start_research" "mcp__researchdesk__get_research" "mcp__researchdesk__search_papers"`
and `/mcp` to see the three tools. This was tested through the tunnel (see below). The Desktop steps that follow are kept
for an account that is allowed to add custom connectors; they were not run.

The docs I read on 2026-12-13 (Claude's custom connector pages and Claude Code's MCP page) say:

- Claude connects to a custom connector **from Anthropic's cloud, not from the laptop**, so the address must be public
  https. The Cloudflare tunnel address is.
- A server with no login is added by choosing **No sign-in**. Our service has no login (a handle is not proof of identity).
- A URL ending in `/sse` selects the older SSE transport. Ours ends in `/mcp/u/<handle>`, so it should use the default.
- The page does not say whether the default is streamable HTTP. **Not confirmed**: it is what our server speaks, so
  the check below is the proof.
- Menu path: the team message says Settings, Connectors; the docs for the desktop app say **Customize**, then
  **Connectors** (or **Plugins**, if the sidebar shows that), then **Add**, then **Add custom connector**. Use the
  docs' path if the first does not exist. This is a conflict between the message and the docs, not resolved here.
- By default a tool may ask for approval on each call. For the recording, set the three tools to **Always allow** on the
  connector page first, or the prompts interrupt every scene.

Steps:

1. Muskan starts the stack with `RD_PUBLIC=1 deploy/up.sh` and posts the line `mcp  https://<name>.trycloudflare.com/mcp/u/YOURHANDLE`.
2. Open `https://<name>.trycloudflare.com/health` in a browser. Expect an ok reply. If not, the tunnel is not up; ask
   Muskan to look at the `rd-tunnel` container.
3. In Claude Desktop add a custom connector named `researchdesk` with the URL ending in `/mcp/u/satyaa`, **No sign-in**.
4. Confirm the connector lists three tools: `start_research`, `get_research`, `search_papers`.
5. Ask: "Use start_research with the question 'raft leader election' and a deadline of 120 seconds." Then ask Claude
   to call `get_research` on the returned job id until the status is final.
6. Report to the team: the exact reply (job id, final status, completeness) or the exact error text.

Pass: three tools listed, a job id returned, a final status other than `failed`. On a failure, copy the connector's
error text into the team chat; do not retry more than twice before the others connect, because `user_quota` allows
8 calls a minute per handle.

The address changes every time the stack comes up. Everyone adds the connector again after Part 2 starts.

## 4. The scenes

**The synthetic corpus.** The provider returns paper ids of a synthetic corpus ("Synthetic paper 17"), not real
papers. Say so on camera: the experiment measures how calls are shared, not the quality of the papers.

**Time.** `deploy/up.sh` runs at `RD_TIME_SCALE=0.1` unless `RD_TIME_SCALE` is set. A 120 s job then takes about 12 real
seconds, and a "minute" of quota is 6 real seconds. Keep the default for the video: a job finishes while the viewer is
still watching.

### Scene 1: three handles at once (Mode A)

1. Muskan, Sruthilaya and Satyaa each add the connector with their own handle (`muskan`, `sruthilaya`, `satyaa`).
2. On a count of three, each pastes the same request, so the searches overlap and merge:
   "Call start_research with question 'How do Raft and Paxos choose a leader?' and plan [["raft leader election", "paxos leader"], ["raft log replication"]]. Then call get_research until it is final."
3. The control room shows three jobs, then calls and merged calls.

Pass: three finished briefs; `merged` or `cache_hits` above 0 in the control room; violations 0. A repeat of an
identical plan is what makes a merge likely; two users sending the same query at the same moment is the merge.

### Scene 2: four subagents, one tool (Mode B), Satyaa

1. In a terminal in an empty folder: `claude mcp add --transport http researchdesk https://<name>.trycloudflare.com/mcp/u/satyaa`.
   (Command from the Claude Code MCP page, read 2026-12-13.)
2. Check with `/mcp` inside Claude Code that `researchdesk` is connected and shows three tools.
3. Create `.claude/agents/paper-searcher.md`:

   ```
   ---
   name: paper-searcher
   description: Searches papers with search_papers and reports the paper ids. Use for any literature search.
   tools: mcp__researchdesk__search_papers
   ---
   Call search_papers once or twice for the topic you are given. Return the paper ids and the "source" field of each result. Never use another tool.
   ```

4. Ask: "Use four paper-searcher subagents in parallel, one each for: raft, paxos, leader election, log replication."
5. The control room shows four searches arriving from `satyaa` and sharing the 3 s pacing.

**Tested 2026-12-13 (Claude Code 2.1.329, a local stdio server, not the tunnel):** a subagent whose file says
`tools: mcp__researchdesk__search_papers` could call `search_papers` and reported that `start_research` "is not
available to me". The same subagent file without the `tools` line called `start_research`. So the `tools` field
limits a subagent to one tool of an MCP server, in the form `mcp__<server>__<tool>`, and the limit is not just the
model holding back. The server name in the tool is the name given to `claude mcp add` (here `researchdesk`), so keep
that name in Scene 2.

**Tested through the tunnel, 2026-12-14 00:23 (Claude Code, handle `satyaa`, the address of that night's stack):** `claude mcp add
--transport http researchdesk <address>/mcp/u/satyaa` in an empty folder showed Connected; the three tools were listed;
`start_research` then `get_research` finished `on_time` with completeness 1.0 (2 of 2 subagents); a subagent with
`tools: mcp__researchdesk__search_papers` got provider paper ids from `search_papers` and said `start_research` "is not
available to me". Not tested: the Claude Desktop custom connector (needs the app), and the Desktop "Code" tab.

Whether the Claude Desktop "Code" tab reads `.claude/agents/` the same way the terminal does was not checked. If it
does not, record this scene from the terminal.

Pass: four subagents ran, each only `search_papers`, results show `source` values, violations 0.

### Scene 3: one handle floods, the others keep their share

1. `satyaa` asks a subagent set to run `search_papers` in a loop with 30 different queries ("raft 1" ... "raft 30").
2. At the same time, `muskan` runs one `start_research` from Scene 1.
3. The control room's Users table shows `satyaa` with quota drops and `muskan` with none, and violations still 0.

Pass: `user_quota` drops for `satyaa` only; `muskan`'s job still finishes. The quota is 8 calls a minute and 10 queued
requests per handle (`deploy/up.sh`, public mode). A `user_quota` drop is a normal answer, not an error: the tool
returns `status "dropped"` with the reason.

## 5. Fallback if the tunnel fails: local stdio

The server runs on the laptop with no tunnel: `python -m researchdesk.mcp` (stdio, user `anon`), with `RD_API_URL`
pointing at a Compose stack (`docker compose up -d` from the repository root). In Claude Code:
`claude mcp add researchdesk -- python -m researchdesk.mcp`. This shows Scenes 1 and 2 with one user. Scene 3 needs
a handle in the address, so with stdio it cannot show two users; say so on camera.

Not tested here: the local stdio run was not executed on 2026-12-13 (no Docker stack was started). The commands are
from `src/researchdesk/mcp/__main__.py` and the Claude Code MCP page.

## 6. Recording checklist

- Control room open in a browser next to the chat (`board`, port 8004 on the app instance).
- Connector tools set to **Always allow**; notifications off.
- Record each scene as its own take; keep the first working take of each as a backup.
- Verify after recording: the video shows a brief, a merge, a `user_quota` row and violations 0. If a scene is missing,
  re-record that scene only.
- After the session Muskan runs `deploy/down.sh` and checks 0 instances are left.

## 7. Sources read on 2026-12-13

- https://code.claude.com/docs/en/mcp (first 40,000 characters verbatim; the timeout and output-limit sections were not read verbatim)
- https://code.claude.com/docs/en/sub-agents (first 40,000 of about 114,000 characters verbatim; the tool-filter and MCP-name rules from a summary only)
- https://claude.com/docs/connectors/custom/add-unlisted and https://claude.com/docs/connectors/getting-started.md
- Not checked: the app itself. The docs may differ from the Desktop version on the team's laptops.
