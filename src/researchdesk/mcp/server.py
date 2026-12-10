"""The Research Desk MCP tools (contract section 7, task T12): a thin wrapper over the Job API.

Three tools: `start_research` (POST /jobs), `get_research` (GET /jobs/{id}), `search_papers` (POST /search). The
server holds no state. Every call it makes to the Job API uses client `claude`, the caller's `user`, and the run id
from `RD_RUN_ID`. The measured system never goes through here: the harness calls the Job API directly.

The caller's `user` is not read from the tool arguments. The HTTP front door (`researchdesk.mcp.app`) puts the handle
from `/mcp/u/{user}` into the `x-rd-user` request header, replacing any header a client sent, and the tools read it
from `ctx.headers`. Over stdio there are no headers and the user is `anon`. A handle is not a login (contract
section 3): anyone can claim any handle.

Written against mcp 2.x, where `FastMCP` is called `MCPServer`
(https://py.sdk.modelcontextprotocol.io/, `ctx.headers`: https://py.sdk.modelcontextprotocol.io/handlers/context/).
"""
from __future__ import annotations

import httpx
from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError

from researchdesk import contracts as c

USER_HEADER = "x-rd-user"
MAX_DEADLINE_S = 3600


def caller_user(ctx: Context) -> str:
    """The handle of the caller: the header the front door set, `anon` over stdio or if it is not a valid handle."""
    headers = ctx.headers or {}
    user = headers.get(USER_HEADER, "anon")
    return user if c.valid_user(user) else "anon"


def _deadline_ms(deadline_s: float) -> int:
    if not 0 < deadline_s <= MAX_DEADLINE_S:
        raise ToolError(f"deadline_s must be more than 0 and at most {MAX_DEADLINE_S}.")
    return max(int(deadline_s * 1000), 1)


def build_server(settings: c.Settings, transport: httpx.AsyncBaseTransport | None = None) -> MCPServer:
    """The tools, calling the Job API at `settings.api_url`. `transport` lets a test stand in for the API."""
    server = MCPServer(
        "researchdesk",
        instructions=(
            "Research Desk runs deep-research jobs against a shared, rate-limited paper-search budget. Use "
            "start_research for a question that needs several searches, then get_research until the status is final. "
            "Use search_papers for one quick search. Deadlines are in seconds of the service's own clock."
        ),
    )

    async def call(method: str, path: str, *, timeout_s: float, json: dict | None = None) -> httpx.Response:
        try:
            async with httpx.AsyncClient(base_url=settings.api_url, transport=transport, timeout=timeout_s) as http:
                return await http.request(method, path, json=json)
        except httpx.HTTPError as err:
            raise ToolError(f"The research service is not reachable right now ({type(err).__name__}). Try again.")

    def fail(res: httpx.Response, what: str) -> ToolError:
        try:
            detail = res.json().get("detail", res.text)
        except ValueError:
            detail = res.text
        return ToolError(f"{what} failed (HTTP {res.status_code}): {detail}")

    @server.tool()
    async def start_research(question: str, deadline_s: float = 120, plan: list[list[str]] | None = None,
                             ctx: Context = None) -> dict:
        """Start a deep-research job: one question answered by several subagents that search papers in parallel.

        Returns a job_id straight away. Call get_research with it every few seconds until the status is final
        (on_time, late, expired, rejected or failed). A job can be rejected at once when the service is too busy to
        finish it before the deadline; the reply then says status "rejected", and a shorter question or a longer
        deadline_s may help.

        Args:
            question: The research question, in plain words.
            deadline_s: How long the whole job may take, in seconds. The default is 120.
            plan: Optional. One list of search queries per subagent, for example [["raft consensus", "paxos"],
                ["leader election"]]. Leave it out and the service plans the searches itself.
        """
        if not question.strip():
            raise ToolError("question must not be empty.")
        if plan is not None and (not plan or any(not queries for queries in plan)):
            raise ToolError("plan needs at least one subagent, and each subagent needs at least one query.")
        request = c.JobRequest(
            question=question, deadline_ms=_deadline_ms(deadline_s), client=c.Client.CLAUDE.value,
            run_id=settings.run_id, user=caller_user(ctx),
            plan=None if plan is None else [c.SubagentPlan(i, list(q)) for i, q in enumerate(plan)])
        res = await call("POST", "/jobs", timeout_s=30, json=request.to_dict())
        if res.status_code != 202:
            raise fail(res, "Starting the research job")
        return res.json()

    @server.tool()
    async def get_research(job_id: str, ctx: Context = None) -> dict:
        """Get the current state of a research job, and its brief once it is final.

        The reply has the job's status, its completeness (the share of subagents that finished), and one entry per
        subagent with the paper ids found at each step. The brief is the subagents list of a final job. Status is
        admitted or running while the job is still going.

        Args:
            job_id: The id start_research returned.
        """
        res = await call("GET", f"/jobs/{job_id}", timeout_s=30)
        if res.status_code == 404:
            raise ToolError(f"There is no job with id {job_id!r}.")
        if res.status_code != 200:
            raise fail(res, "Reading the research job")
        return res.json()

    @server.tool()
    async def search_papers(query: str, deadline_s: float = 60, ctx: Context = None) -> dict:
        """Search for papers once. Cached and identical in-flight searches are reused, so a repeat is cheap.

        The reply has status "ok" with the paper ids, or status "dropped" with a reason. A dropped search is a normal
        answer, not an error: reasons are queue_full, deadline_unmeetable, provider_error, retry_budget_exhausted and
        user_quota (this handle is over its share of the shared budget; wait a minute). The source field says whether
        the result came from the cache, merged with another search, or from the provider.

        Args:
            query: What to search for, in plain words.
            deadline_s: How long to wait for a result, in seconds. The default is 60.
        """
        if not query.strip():
            raise ToolError("query must not be empty.")
        deadline_ms = _deadline_ms(deadline_s)
        request = c.SearchRequest(query=query, deadline_ms=deadline_ms, client=c.Client.CLAUDE.value,
                                  run_id=settings.run_id, user=caller_user(ctx))
        wait_s = c.to_real_ms(deadline_ms, settings.time_scale) / 1000 + 15  # the API holds the call until a result
        res = await call("POST", "/search", timeout_s=wait_s, json=request.to_dict())
        if res.status_code in (200, 429, 503):  # ok, or dropped with a reason in the body
            return res.json()
        raise fail(res, "The search")

    return server
