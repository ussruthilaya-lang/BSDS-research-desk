"""Gateway, third part (task T6, service half): queue policies, per-user quotas, POST /admit."""
import asyncio

import pytest
from fastapi.testclient import TestClient

from researchdesk import contracts as c
from researchdesk.gateway import admission
from researchdesk.gateway.app import create_app
from researchdesk.gateway.core import Gateway
from researchdesk.gateway.queueing import LaneQueue, make_queue
from tests.test_gateway import SCALE, S, FakeProvider, r, req, run  # noqa: F401  (r is an autouse fixture)


def settings(**kw):
    return c.Settings(time_scale=SCALE, run_id="t", **kw)


# ------------------------------------------------------------- the queue ---


class Item:
    def __init__(self, name, job="j", user="anon"):
        self.name, self.req = name, c.DispatchRequest(key=name, deadline_ms=1, client="test", run_id="t",
                                                     trace_id=f"tr-{name}", job_id=job, user=user)


def drain(q):
    out = []
    while len(q):
        out.append(q.popleft().name)
    return out


def test_fifo_is_first_in_first_out():
    q = make_queue("fifo")
    for name, job in (("a1", "A"), ("a2", "A"), ("b1", "B"), ("a3", "A")):
        q.append(Item(name, job))
    assert drain(q) == ["a1", "a2", "b1", "a3"]


def test_round_robin_takes_one_request_per_job_in_turn():
    q = make_queue("round_robin")
    for name, job in (("a1", "A"), ("a2", "A"), ("a3", "A"), ("b1", "B"), ("c1", "C"), ("c2", "C")):
        q.append(Item(name, job))
    assert drain(q) == ["a1", "b1", "c1", "a2", "c2", "a3"]


def test_fair_user_takes_one_request_per_user_in_turn():
    q = make_queue("fair_user")
    for name, user in (("f1", "flood"), ("f2", "flood"), ("f3", "flood"), ("q1", "quiet")):
        q.append(Item(name, user=user))
    assert drain(q) == ["f1", "q1", "f2", "f3"]


def test_a_new_lane_joins_the_back_of_the_turn_order_and_a_retry_goes_to_the_back_of_its_lane():
    q = make_queue("round_robin")
    q.append(Item("a1", "A"))
    q.append(Item("a2", "A"))
    first = q.popleft()  # a1; lane A still has a2 and goes to the back of the turn order
    q.append(Item("b1", "B"))  # B is new: it joins behind A
    q.append(first)  # a1 comes back as a retry: the back of lane A, behind a2
    assert drain(q) == ["a2", "b1", "a1"]


def test_make_queue_rejects_an_unknown_policy_and_len_counts_everything():
    with pytest.raises(ValueError):
        make_queue("lifo")
    q = LaneQueue(lambda p: p.req.user)
    q.append(Item("x", user="u1"))
    q.append(Item("y", user="u2"))
    assert len(q) == 2


def _order_after_a_held_first_call(policy, requests):
    """Hold the first call in flight, queue `requests` behind it, release, and return the provider's order."""
    hold = asyncio.Event()
    p = FakeProvider(hold=hold)

    async def go(gw, p):
        first = asyncio.create_task(gw.dispatch(req(key="first", deadline_ms=600_000)))
        await asyncio.sleep(0.02)
        tasks = []
        for r_ in requests:
            tasks.append(asyncio.create_task(gw.dispatch(r_)))
            await asyncio.sleep(0.001)
        hold.set()
        await asyncio.gather(first, *tasks)
        return p.keys[1:]

    return run(go, settings=settings(queue_policy=policy), provider=p)


def test_the_gateway_serves_in_each_policys_order():
    reqs = [req(key=k, job_id=j, user=u, deadline_ms=600_000)
            for k, j, u in (("a1", "A", "ann"), ("a2", "A", "ann"), ("a3", "A", "ann"), ("b1", "B", "bob"),
                            ("c1", "C", "cy"))]
    assert _order_after_a_held_first_call("fifo", reqs) == ["a1", "a2", "a3", "b1", "c1"]
    assert _order_after_a_held_first_call("round_robin", reqs) == ["a1", "b1", "c1", "a2", "a3"]
    assert _order_after_a_held_first_call("fair_user", reqs) == ["a1", "b1", "c1", "a2", "a3"]


def test_fair_user_serves_a_quiet_user_ahead_of_a_flood():
    reqs = [req(key=f"f{i}", user="flood", deadline_ms=600_000) for i in range(4)]
    reqs.append(req(key="quiet", user="quiet", deadline_ms=600_000))
    assert _order_after_a_held_first_call("fair_user", reqs) == ["f0", "quiet", "f1", "f2", "f3"]


# ----------------------------------------------------------- user quotas ---


def test_a_flooding_user_gets_at_most_the_cap_a_minute_and_a_quiet_user_gets_everything():
    """RD_USER_CALLS_PER_MIN=8: one user sends 30 searches in a minute, another sends 5."""
    s = settings(user_calls_per_min=8, queue_policy="fair_user")
    window_ms = 60_000 * SCALE  # a simulated minute, in real ms

    async def go(gw, p):
        async def send(user, n, every_s, tag):
            tasks = []
            for i in range(n):
                tasks.append(asyncio.create_task(gw.dispatch(req(key=f"{tag}{i}", user=user, deadline_ms=600_000))))
                await asyncio.sleep(every_s)
            return await asyncio.gather(*tasks)

        flood, quiet = await asyncio.gather(send("flood", 30, 0.013, "f"), send("quiet", 5, 0.08, "q"))
        return flood, quiet, p

    flood, quiet, p = run(go, settings=s)
    assert all(x.status == "ok" for x in quiet)  # the second user gets all 5 through
    ok = [x for x in flood if x.status == "ok"]
    dropped = [x for x in flood if x.status == "dropped"]
    assert len(ok) <= 8 and len(dropped) >= 22
    assert {x.reason for x in dropped} == {"user_quota"}
    flood_starts = [t for t, u in zip(p.starts, p.users) if u == "flood"]
    for t in flood_starts:  # in any rolling minute, at most 8 calls
        assert sum(1 for x in flood_starts if t - window_ms < x <= t) <= 8


def test_a_dropped_for_quota_request_costs_no_provider_call():
    s = settings(user_calls_per_min=1)

    async def go(gw, p):
        first = await gw.dispatch(req(key="a", user="u", deadline_ms=600_000))
        second = await gw.dispatch(req(key="b", user="u", deadline_ms=600_000))
        return first, second, p

    first, second, p = run(go, settings=s)
    assert first.status == "ok" and (second.status, second.reason, second.request_id) == ("dropped", "user_quota", None)
    assert len(p.starts) == 1


def test_a_users_quota_frees_up_after_a_simulated_minute():
    s = settings(user_calls_per_min=1)

    async def go(gw, p):
        first = await gw.dispatch(req(key="a", user="u", deadline_ms=600_000))
        await asyncio.sleep(60_000 * SCALE / 1000 + 0.05)  # a minute of simulated time passes
        second = await gw.dispatch(req(key="b", user="u", deadline_ms=600_000))
        return first, second

    first, second = run(go, settings=s)
    assert first.status == second.status == "ok"


def test_the_user_queue_cap_counts_only_requests_waiting_in_the_queue():
    hold = asyncio.Event()
    p = FakeProvider(hold=hold)

    async def go(gw, p):
        first = asyncio.create_task(gw.dispatch(req(key="in-flight", user="u", deadline_ms=600_000)))
        await asyncio.sleep(0.02)  # in flight: it is not in the queue
        queued = [asyncio.create_task(gw.dispatch(req(key=f"q{i}", user="u", deadline_ms=600_000))) for i in range(2)]
        await asyncio.sleep(0.01)
        over = await asyncio.wait_for(gw.dispatch(req(key="over", user="u", deadline_ms=600_000)), 1)  # a missing drop fails, not hangs
        other = asyncio.create_task(gw.dispatch(req(key="other", user="v", deadline_ms=600_000)))
        await asyncio.sleep(0.01)
        hold.set()
        done = await asyncio.gather(first, *queued, other)
        return over, done

    over, done = run(go, settings=settings(user_queue_max=2), provider=p)
    assert (over.status, over.reason) == ("dropped", "user_quota")
    assert all(d.status == "ok" for d in done)  # the other user was not affected


def test_a_retry_cannot_push_a_user_past_the_cap():
    p = FakeProvider(fail_first=2)

    async def go(gw, p):
        gw._rng = type("Low", (), {"uniform": staticmethod(lambda lo, hi: lo)})()  # no backoff wait
        return await gw.dispatch(req(user="u", deadline_ms=600_000))

    res = run(go, settings=settings(user_calls_per_min=2), provider=p)
    assert (res.status, res.reason) == ("dropped", "user_quota")
    assert len(p.starts) == 2  # the third attempt was stopped before it took a call


def test_quota_counters_return_to_zero_when_everything_is_done():
    async def go(gw, p):
        await asyncio.gather(*[gw.dispatch(req(key=f"k{i}", user="u", deadline_ms=600_000)) for i in range(3)])
        await gw.dispatch(req(key="late", user="u", deadline_ms=5))  # dropped at the head
        return gw._unsent["u"], gw._queued_by_user["u"]

    assert run(go, settings=settings(user_calls_per_min=50)) == (0, 0)


def test_no_caps_by_default():
    async def go(gw, p):
        return await asyncio.gather(*[gw.dispatch(req(key=f"k{i}", user="u", deadline_ms=600_000)) for i in range(6)])

    assert all(x.status == "ok" for x in run(go))


# ------------------------------------------------------------- admission ---


def areq(**kw):
    base = dict(job_id="j", n_subagents=3, k=3, deadline_ms=120_000, expected_hit_rate=0.0, user="anon")
    return c.AdmitRequest(**{**base, **kw})


def test_the_estimate_is_calls_plus_queue_depth_times_the_pacing_gap():
    s = c.Settings(pacing_ms=3000)
    assert admission.estimate_ms(s, areq(), 0) == 27_000  # 9 calls
    assert admission.estimate_ms(s, areq(), 10) == 57_000  # 9 + 10 queued
    assert admission.estimate_ms(s, areq(expected_hit_rate=0.5), 0) == 13_500  # 4.5 calls


def test_reject_when_the_estimate_exceeds_the_deadline():
    s = c.Settings()
    ok = admission.decide(s, areq(deadline_ms=27_000), 0)
    assert (ok.admitted, ok.estimated_ms, ok.reason) == (True, 27_000, None)  # equal is fine
    no = admission.decide(s, areq(deadline_ms=26_999), 0)
    assert (no.admitted, no.reason) == (False, "deadline_unmeetable")
    assert not admission.decide(s, areq(deadline_ms=120_000), 40).admitted  # a deep queue pushes it over


def test_reject_with_user_quota_when_the_job_alone_needs_more_calls_than_the_cap_allows():
    s = c.Settings(user_calls_per_min=8)
    # 15 calls; a 2 minute deadline allows 16, a 1 minute deadline allows 8
    assert admission.decide(s, areq(n_subagents=3, k=5, deadline_ms=120_000), 0).admitted
    res = admission.decide(s, areq(n_subagents=3, k=5, deadline_ms=60_000), 0)
    assert (res.admitted, res.reason) == (False, "user_quota")
    assert admission.decide(c.Settings(user_calls_per_min=0), areq(n_subagents=3, k=5, deadline_ms=120_000), 0).admitted


def test_gateway_admit_uses_the_live_queue_depth():
    hold = asyncio.Event()
    p = FakeProvider(hold=hold)

    async def go(gw, p):
        first = asyncio.create_task(gw.dispatch(req(key="first", deadline_ms=600_000)))
        await asyncio.sleep(0.02)
        queued = [asyncio.create_task(gw.dispatch(req(key=f"q{i}", deadline_ms=600_000))) for i in range(4)]
        await asyncio.sleep(0.01)
        verdict = gw.admit(areq())
        hold.set()
        await asyncio.gather(first, *queued)
        return verdict

    verdict = run(go, provider=p)
    assert verdict.estimated_ms == (9 + 4) * 3000  # four requests were waiting


def test_http_admit_answers_200_either_way_counts_and_emits(r):
    with TestClient(create_app(S, send=FakeProvider())) as client:
        yes = client.post("/admit", json=areq().to_dict())
        no = client.post("/admit", json=areq(deadline_ms=1000).to_dict())
        text = client.get("/metrics").text
    assert yes.status_code == no.status_code == 200
    assert c.AdmitResult.from_dict(yes.json()).admitted and not c.AdmitResult.from_dict(no.json()).admitted
    assert no.json()["reason"] == "deadline_unmeetable"
    assert 'rd_admission_total{run_id="t",decision="admitted"} 1' in text
    assert 'rd_admission_total{run_id="t",decision="rejected"} 1' in text
    evs = [c.EventRecord.from_json(f[c.EVENT_FIELD]) for _i, f in r.xrange(c.EVENT_STREAM)]
    adm = [e for e in evs if e.event == "gateway.admission"]
    assert [e.fields["admitted"] for e in adm] == [True, False] and adm[0].job_id == "j"


def test_http_admit_bad_requests_get_400():
    with TestClient(create_app(S, send=FakeProvider())) as client:
        assert client.post("/admit", json={"job_id": "j"}).status_code == 400
        assert client.post("/admit", json=areq(n_subagents=0).to_dict()).status_code == 400
        assert client.post("/admit", json=areq(k=0).to_dict()).status_code == 400
        assert client.post("/admit", json=areq(expected_hit_rate=1.5).to_dict()).status_code == 400
        assert client.post("/admit", json=areq(user="Bad User").to_dict()).status_code == 400


def test_http_a_quota_drop_replies_429_not_503():
    with TestClient(create_app(settings(user_calls_per_min=1), send=FakeProvider())) as client:
        body = req(user="u", deadline_ms=600_000).to_dict()
        assert client.post("/dispatch", json=body).status_code == 200
        res = client.post("/dispatch", json=body)
    assert res.status_code == 429 and res.json()["reason"] == "user_quota"
