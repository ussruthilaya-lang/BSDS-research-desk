"""The public MCP service (task T12, contract section 7).

A real server runs on a local port in a thread, with a fake Job API behind it, and the official `mcp` client calls
it. The fake API records what the tools send, so the tests can check client, run id and user.
"""
import asyncio
import json
import socket
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn
from mcp import Client, StdioServerParameters

from researchdesk import contracts as c
from researchdesk.mcp import app as mcp_app
from researchdesk.mcp.app import create_app, route, security_settings

ROOT = Path(__file__).resolve().parents[1]
JOB_VIEW = {"job_id": "j1", "status": "running", "completeness": 0.0, "n_subagents": 2, "subagents": [],
            "created_at_ms": 1, "finished_at_ms": None}
OK = {"status": "ok", "key": "raft", "paper_ids": [4, 8], "latency_ms": 12.0, "source": "provider",
      "corpus_version": 0, "reason": None}
H = {"content-type": "application/json", "accept": "application/json, text/event-stream"}


class FakeApi:
    """Stands in for the Job API: records every request and answers by path and query."""

    def __init__(self):
        self.seen: list[tuple[str, str, dict | None]] = []
        self.down = False

    def __call__(self, req: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("down", request=req)
        body = json.loads(req.content) if req.content else None
        self.seen.append((req.method, req.url.path, body))
        if req.method == "POST" and req.url.path == "/jobs":
            return httpx.Response(202, json={"job_id": "j1", "trace_id": "j1", "status": "admitted"})
        if req.method == "GET" and req.url.path == "/jobs/j1":
            return httpx.Response(200, json=JOB_VIEW)
        if req.method == "GET":
            return httpx.Response(404, json={"detail": "unknown job"})
        if req.url.path == "/search":
            q = body["query"]
            if q == "flood":
                return httpx.Response(429, json={**OK, "status": "dropped", "paper_ids": [], "source": None,
                                                 "reason": "user_quota"})
            if q == "busy":
                return httpx.Response(503, json={**OK, "status": "dropped", "paper_ids": [], "source": None,
                                                 "reason": "queue_full"})
            if q == "bad":
                return httpx.Response(400, json={"detail": "invalid search request"})
            return httpx.Response(200, json=OK)
        return httpx.Response(500, json={"detail": "unexpected"})

    def users(self):
        return [b["user"] for _m, _p, b in self.seen if b]


class Running:
    def __init__(self, settings: c.Settings):
        self.api = FakeApi()
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        self.port = sock.getsockname()[1]
        sock.close()
        app = create_app(settings, transport=httpx.MockTransport(self.api))
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="error"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        end = time.time() + 10
        while not self.server.started and time.time() < end:
            time.sleep(0.02)
        assert self.server.started

    def url(self, path="/mcp"):
        return f"http://127.0.0.1:{self.port}{path}"

    def stop(self):
        self.server.should_exit = True
        self.thread.join(10)


@pytest.fixture
def svc():
    s = Running(c.Settings(api_url="http://api", run_id="demo", time_scale=0.1))
    yield s
    s.stop()


def call(url, tool, args):
    async def go():
        async with Client(url) as client:
            return await client.call_tool(tool, args)

    return asyncio.run(go())


def text(result):
    return json.loads(result.content[0].text)


# ------------------------------------------------------------ the tools ---


def test_the_three_tools_are_listed_with_descriptions_and_without_the_context_argument(svc):
    async def go():
        async with Client(svc.url("/mcp/u/ann")) as client:
            return (await client.list_tools()).tools

    tools = {t.name: t for t in asyncio.run(go())}
    assert set(tools) == set(c.MCP_TOOLS) == {"start_research", "get_research", "search_papers"}
    assert all(t.description and len(t.description) > 80 for t in tools.values())
    for name, expected in c.MCP_TOOLS.items():  # the argument names the contract lists, and no ctx
        assert set(tools[name].input_schema["properties"]) == set(expected), name


def test_start_research_posts_a_job_as_claude_with_the_run_id_the_handle_and_the_plan(svc):
    res = call(svc.url("/mcp/u/ann"), "start_research",
               {"question": "how does raft elect a leader?", "deadline_s": 90, "plan": [["raft election"], ["term", "vote"]]})
    assert not res.is_error and text(res)["job_id"] == "j1" and text(res)["status"] == "admitted"
    _m, path, body = svc.api.seen[0]
    job = c.JobRequest.from_dict(body)  # a valid JobRequest, field for field
    assert path == "/jobs" and (job.client, job.run_id, job.user) == ("claude", "demo", "ann")
    assert job.deadline_ms == 90_000 and job.question == "how does raft elect a leader?"
    assert [(p.subagent_id, p.queries) for p in job.plan] == [(0, ["raft election"]), (1, ["term", "vote"])]


def test_start_research_without_a_plan_leaves_planning_to_the_service(svc):
    call(svc.url("/mcp/u/ann"), "start_research", {"question": "q"})
    body = svc.api.seen[0][2]
    assert body["plan"] is None and body["deadline_ms"] == 120_000


def test_get_research_returns_the_job_view_and_an_unknown_job_is_a_tool_error(svc):
    ok = call(svc.url("/mcp/u/ann"), "get_research", {"job_id": "j1"})
    assert not ok.is_error and text(ok) == JOB_VIEW
    c.JobView.from_dict(text(ok))  # parses as the contract's JobView
    missing = call(svc.url("/mcp/u/ann"), "get_research", {"job_id": "nope"})
    assert missing.is_error and "no job" in missing.content[0].text.lower()


def test_search_papers_returns_the_result_and_a_dropped_search_is_an_answer_not_an_error(svc):
    ok = call(svc.url("/mcp/u/ann"), "search_papers", {"query": "raft"})
    assert not ok.is_error and text(ok)["paper_ids"] == [4, 8]
    body = svc.api.seen[0][2]
    assert (body["client"], body["run_id"], body["user"], body["deadline_ms"]) == ("claude", "demo", "ann", 60_000)
    for query, reason in (("flood", "user_quota"), ("busy", "queue_full")):
        dropped = call(svc.url("/mcp/u/ann"), "search_papers", {"query": query})
        assert not dropped.is_error and text(dropped)["status"] == "dropped" and text(dropped)["reason"] == reason
    assert call(svc.url("/mcp/u/ann"), "search_papers", {"query": "bad"}).is_error  # a 400 is a real error


def test_bad_arguments_are_tool_errors_and_never_reach_the_api(svc):
    url = svc.url("/mcp/u/ann")
    assert call(url, "start_research", {"question": "  "}).is_error
    assert call(url, "start_research", {"question": "q", "deadline_s": 0}).is_error
    assert call(url, "start_research", {"question": "q", "deadline_s": 99999}).is_error
    assert call(url, "start_research", {"question": "q", "plan": [[]]}).is_error
    assert call(url, "start_research", {"question": "q", "plan": []}).is_error
    assert call(url, "search_papers", {"query": ""}).is_error
    assert svc.api.seen == []


def test_an_unreachable_job_api_is_a_clear_tool_error(svc):
    svc.api.down = True
    res = call(svc.url("/mcp/u/ann"), "get_research", {"job_id": "j1"})
    assert res.is_error and "not reachable" in res.content[0].text


# ------------------------------------------------------------ the handle ---


def test_two_handles_show_up_as_two_different_users(svc):
    call(svc.url("/mcp/u/ann"), "search_papers", {"query": "raft"})
    call(svc.url("/mcp/u/bob-2"), "search_papers", {"query": "raft"})
    call(svc.url("/mcp"), "search_papers", {"query": "raft"})
    assert svc.api.users() == ["ann", "bob-2", "anon"]


def test_handles_in_flight_at_once_do_not_mix(svc):
    async def go():
        async def one(handle):
            async with Client(svc.url(f"/mcp/u/{handle}")) as client:
                return [await client.call_tool("search_papers", {"query": "raft"}) for _ in range(3)]

        await asyncio.gather(*[one(h) for h in ("ann", "bob", "cy", "di")])

    asyncio.run(go())
    by_user = {u: svc.api.users().count(u) for u in ("ann", "bob", "cy", "di")}
    assert by_user == {"ann": 3, "bob": 3, "cy": 3, "di": 3}


@pytest.mark.parametrize("path", ["/mcp/u/Bad", "/mcp/u/has space", "/mcp/u/" + "a" * 33, "/mcp/u/", "/mcp/u/a_b",
                                  "/mcp/u/a/b"])
def test_a_bad_handle_gets_400(svc, path):
    res = httpx.post(svc.url(path), headers=H, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert res.status_code == 400 and "user must match" in res.json()["detail"]
    assert svc.api.seen == []


def test_the_longest_valid_handle_and_a_trailing_slash_work(svc):
    handle = "a1-" + "b" * 29  # 32 characters
    assert len(handle) == 32
    assert not call(svc.url(f"/mcp/u/{handle}"), "search_papers", {"query": "raft"}).is_error
    assert svc.api.users() == [handle]
    assert route("/mcp/u/ann/") == "ann"


def test_a_client_cannot_pick_its_user_with_a_header(svc):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "search_papers", "arguments": {"query": "raft"}}}
    res = httpx.post(svc.url("/mcp/u/ann"), headers={**H, "x-rd-user": "root"}, json=body)
    assert res.status_code == 200
    res = httpx.post(svc.url("/mcp"), headers={**H, "x-rd-user": "root"}, json=body)  # also not on the anon path
    assert res.status_code == 200
    assert svc.api.users() == ["ann", "anon"]


# ------------------------------------------------------------ the front door ---


def test_health_and_unknown_paths(svc):
    assert httpx.get(svc.url("/health")).json() == {"status": "ok", "service": "mcp", "contract_version": "1"}
    assert httpx.post(svc.url("/nope"), headers=H, json={}).status_code == 404
    assert httpx.post(svc.url("/mcp/user/ann"), headers=H, json={}).status_code == 404


def test_replies_are_plain_json_not_a_stream(svc):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    res = httpx.post(svc.url("/mcp/u/ann"), headers=H, json=body)
    assert res.headers["content-type"].startswith("application/json")  # Cloudflare quick tunnels have no SSE
    assert {t["name"] for t in res.json()["result"]["tools"]} == set(c.MCP_TOOLS)


def test_a_foreign_host_is_refused_and_the_public_host_is_accepted_only_when_set(svc):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    tunnel = "calm-river-1234.trycloudflare.com"
    assert httpx.post(svc.url(), headers={**H, "host": tunnel}, json=body).status_code == 421  # not set yet
    assert httpx.post(svc.url(), headers={**H, "host": "evil.example.com"}, json=body).status_code == 421
    with_host = Running(c.Settings(api_url="http://api", public_host=tunnel))
    try:
        assert httpx.post(with_host.url(), headers={**H, "host": tunnel}, json=body).status_code == 200
        assert httpx.post(with_host.url(), headers={**H, "host": "evil.example.com"}, json=body).status_code == 421
        assert httpx.post(with_host.url(), headers={**H, "host": tunnel, "origin": "https://evil.example.com"},
                          json=body).status_code == 403
    finally:
        with_host.stop()


def test_security_settings_name_localhost_and_the_public_host():
    s = security_settings("x.trycloudflare.com")
    assert "localhost:*" in s.allowed_hosts and "x.trycloudflare.com" in s.allowed_hosts
    assert "https://x.trycloudflare.com" in s.allowed_origins
    assert "x.trycloudflare.com" not in security_settings("").allowed_hosts


def test_the_module_level_app_exists_for_compose():
    assert callable(mcp_app.app)  # `uvicorn researchdesk.mcp.app:app`, as docker-compose.yml runs it


# ------------------------------------------------------------ stdio ---


def test_stdio_lists_the_tools_for_local_development():
    params = StdioServerParameters(command=sys.executable, args=["-m", "researchdesk.mcp"],
                                   env={"PYTHONPATH": f"{ROOT / 'src'}:{ROOT}", "RD_API_URL": "http://127.0.0.1:9"})

    async def go():
        async with Client(params) as client:
            tools = (await client.list_tools()).tools
            err = await client.call_tool("get_research", {"job_id": "x"})
            return tools, err

    tools, err = asyncio.run(go())
    assert {t.name for t in tools} == set(c.MCP_TOOLS)
    assert err.is_error and "not reachable" in err.content[0].text
