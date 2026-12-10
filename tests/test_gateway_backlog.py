"""Admission by the admitted backlog (task T6 follow-up, contract section 5): the gateway counts the calls the
admitted jobs still owe, not its queue depth, which never exceeded the number of workers and so never rejected a job."""
import asyncio

import pytest
from fastapi.testclient import TestClient

from researchdesk import contracts as c
from researchdesk.gateway import admission
from researchdesk.gateway.app import create_app
from researchdesk.gateway.core import Gateway
from tests.test_gateway import SCALE, S, FakeProvider, r, req, run  # noqa: F401  (r is an autouse fixture)
from tests.test_gateway_policy import areq, settings


def gateway(**kw):
    return Gateway(settings(**kw), FakeProvider())


def test_an_admitted_job_counts_against_the_next_one():
    gw = gateway()
    first, second = gw.admit(areq(job_id="a")), gw.admit(areq(job_id="b"))
    assert first.estimated_ms == 9 * 3000  # nothing owed yet
    assert second.estimated_ms == (9 + 9) * 3000  # job a still owes its 9 calls
    assert gw.backlog_calls() == 18


def test_jobs_are_rejected_on_the_backlog_before_a_single_search_reaches_the_gateway():
    """The case the queue-depth rule missed: five 3 x 3 jobs with a 120 s deadline arrive; nothing is queued yet."""
    gw = gateway()
    verdicts = [gw.admit(areq(job_id=f"j{i}")) for i in range(5)]
    assert [v.admitted for v in verdicts] == [True, True, True, True, False]  # (9 + 36) x 3 s = 135 s > 120 s
    assert verdicts[4].reason == "admission_rejected"
    assert len(gw.queue) == 0
    assert admission.decide(areq(job_id="late"), gw.settings, len(gw.queue)).admitted  # queue depth would say yes


def test_a_rejected_job_owes_nothing():
    gw = gateway()
    for i in range(4):
        gw.admit(areq(job_id=f"j{i}"))
    before = gw.backlog_calls()
    assert not gw.admit(areq(job_id="no")).admitted
    assert gw.backlog_calls() == before == 36


def test_each_search_sent_writes_off_one_call():
    async def go(gw, p):
        gw.admit(areq(job_id="a"))
        await asyncio.gather(*[gw.dispatch(req(key=f"q{i}", job_id="a", deadline_ms=600_000)) for i in range(4)])
        return gw.backlog_calls()

    assert run(go, settings=settings()) == 9 - 4


def test_a_search_dropped_before_it_is_sent_also_writes_off_its_call():
    async def go(gw, p):
        gw.admit(areq(job_id="a"))
        doomed = await gw.dispatch(req(key="doomed", job_id="a", deadline_ms=5))  # deadline_unmeetable
        assert doomed.reason == "deadline_unmeetable"
        return gw.backlog_calls(), p

    backlog, p = run(go, settings=settings())
    assert backlog == 8 and p.starts == []  # no call was made, and none is owed any more


def test_a_retry_is_not_written_off_a_second_time():
    async def go(gw, p):
        gw.admit(areq(job_id="a"))
        res = await gw.dispatch(req(job_id="a", deadline_ms=600_000))
        assert res.status == "ok" and len(p.starts) == 2  # one failure, one success
        return gw.backlog_calls()

    assert run(go, settings=settings(), provider=FakeProvider(fail_first=1)) == 8


def test_a_caller_that_gives_up_while_queued_writes_off_its_call():
    hold = asyncio.Event()

    async def go(gw, p):
        gw.admit(areq(job_id="a"))
        first = asyncio.create_task(gw.dispatch(req(key="in-flight", job_id="a", deadline_ms=600_000)))
        await asyncio.sleep(0.02)
        gone = asyncio.create_task(gw.dispatch(req(key="gone", job_id="a", deadline_ms=600_000)))
        await asyncio.sleep(0.01)
        gone.cancel()
        hold.set()
        await first
        await asyncio.sleep(0.1)  # the loop reaches the cancelled request
        return gw.backlog_calls()

    assert run(go, settings=settings(), provider=FakeProvider(hold=hold)) == 9 - 2


def test_a_job_drops_out_of_the_backlog_at_its_deadline():
    async def go(gw, p):
        verdict = gw.admit(areq(job_id="a", n_subagents=1, k=1, deadline_ms=3000))  # 3 s simulated is 30 ms real
        assert verdict.admitted and gw.backlog_calls() == 1
        await asyncio.sleep(0.08)
        return gw.backlog_calls()

    assert run(go, settings=settings()) == 0


def test_searches_without_an_admitted_job_do_not_disturb_the_backlog():
    async def go(gw, p):
        gw.admit(areq(job_id="a"))
        await gw.dispatch(req(key="stray", job_id="other", deadline_ms=600_000))
        await gw.dispatch(req(key="mode-b", job_id=None, deadline_ms=600_000))  # a Mode B search has no job
        return gw.backlog_calls()

    assert run(go, settings=settings()) == 9


def test_a_second_admit_of_the_same_job_id_replaces_its_entry():
    gw = gateway()
    gw.admit(areq(job_id="a"))
    gw.admit(areq(job_id="a", n_subagents=1, k=2))
    assert gw.backlog_calls() == 2


def test_the_hit_rate_scales_what_a_job_owes():
    gw = gateway()
    gw.admit(areq(job_id="a", expected_hit_rate=0.5))
    assert gw.backlog_calls() == 5  # 4.5 calls, rounded up


def test_http_admit_estimates_rise_with_each_admitted_job_and_the_event_carries_calls_ahead(r):
    with TestClient(create_app(S, send=FakeProvider())) as client:
        out = [client.post("/admit", json=areq(job_id=f"j{i}").to_dict()).json() for i in range(5)]
    assert [o["estimated_ms"] for o in out] == [27_000, 54_000, 81_000, 108_000, 135_000]
    assert [o["admitted"] for o in out] == [True, True, True, True, False]
    evs = [c.EventRecord.from_json(f[c.EVENT_FIELD]) for _i, f in r.xrange(c.EVENT_STREAM)]
    assert [e.fields["calls_ahead"] for e in evs if e.event == "gateway.admission"] == [0, 9, 18, 27, 36]


def test_the_admit_endpoint_runs_on_the_event_loop_not_in_a_worker_thread():
    """admit() adds and deletes entries of the backlog ledger; two threads doing that at once can raise
    'dictionary changed size during iteration', and the dispatcher edits the same ledger on the loop."""
    import inspect

    from researchdesk.gateway import app as gateway_app

    source = inspect.getsource(gateway_app.create_app)
    assert "async def post_admit" in source
