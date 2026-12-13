"""Staleness in the simulator: the cache layer counts a hit as stale when the cached answer's corpus version is
older than the provider's version now (docs/contracts.md section 8). A result fetched from the provider is never
stale; with no version changes (version_every = 0) nothing is. The frozen E2 sweep does not use this."""
import pytest

from gateway import Gateway
from reuse import ReuseLayer
from sim import Backend, Sim, make_corpus
from system import run_jobs


def layer(version_every, ttl_s=600.0, mode="cache"):
    sim = Sim()
    backend = Backend(sim, make_corpus(50), version_every=version_every)
    return sim, ReuseLayer(sim, Gateway(sim, backend), backend, mode=mode, ttl_s=ttl_s)


def ask(sim, reuse, key, at):
    got = []
    sim.at(at, lambda: reuse.submit(key, at + 1000, got.append, lambda reason: got.append(("dropped", reason))))
    return got


def test_a_hit_from_an_older_corpus_version_is_stale_and_one_from_this_version_is_not():
    sim, reuse = layer(version_every=100.0)
    ask(sim, reuse, "alpha", at=0.0)  # fetched at version 0
    ask(sim, reuse, "alpha", at=50.0)  # hit, corpus still at version 0: fresh
    ask(sim, reuse, "alpha", at=150.0)  # hit, corpus now at version 1: stale
    sim.run()
    assert (reuse.hits, reuse.stale_hits) == (2, 1)


def test_a_result_fetched_from_the_provider_is_never_stale_even_after_a_version_change():
    sim, reuse = layer(version_every=100.0, ttl_s=10.0)  # the entry expires before the next ask: a miss
    ask(sim, reuse, "alpha", at=0.0)
    ask(sim, reuse, "alpha", at=150.0)
    sim.run()
    assert (reuse.hits, reuse.stale_hits) == (0, 0)


def test_nothing_is_stale_when_the_corpus_never_changes():
    sim, reuse = layer(version_every=0.0)
    ask(sim, reuse, "alpha", at=0.0)
    ask(sim, reuse, "alpha", at=400.0)
    sim.run()
    assert (reuse.hits, reuse.stale_hits) == (1, 0)


def test_a_stale_hit_is_still_served_and_counted_once_per_hit():
    sim, reuse = layer(version_every=100.0)
    first = ask(sim, reuse, "alpha", at=0.0)
    again = [ask(sim, reuse, "alpha", at=150.0 + i) for i in range(3)]
    sim.run()
    assert reuse.stale_hits == 3 and all(len(g) == 1 for g in again)
    assert tuple(again[0][0]) == tuple(first[0])  # the old answer, as a cache serves it


def test_a_run_reports_stale_hits_and_changing_versions_do_not_make_briefs_wrong():
    params = dict(workers=16, rate_per_min=3.3333, n_subagents=3, k=3, cluster_size=9, pool_size=60, skew=1.2,
                  duration_s=900, reuse_mode="cache", ttl_s=600.0)
    steady = run_jobs(seed=0, **params)
    moving = run_jobs(seed=0, version_every=120.0, **params)
    assert steady["stale_hits"] == 0 and moving["stale_hits"] > 0
    assert moving["wrong_briefs"] == 0 and moving["violations"] == 0
    assert {k: v for k, v in steady.items() if k != "stale_hits"} == {
        k: v for k, v in run_jobs(seed=0, version_every=0.0, **params).items() if k != "stale_hits"}


def test_a_shorter_cache_lifetime_means_fewer_stale_hits():
    base = dict(workers=16, rate_per_min=3.3333, n_subagents=3, k=3, cluster_size=9, pool_size=60, skew=1.2,
                duration_s=900, reuse_mode="cache", version_every=120.0)
    short = run_jobs(seed=0, ttl_s=60.0, **base)
    long = run_jobs(seed=0, ttl_s=600.0, **base)
    assert short["stale_hits"] / short["cache_hits"] < long["stale_hits"] / long["cache_hits"]
