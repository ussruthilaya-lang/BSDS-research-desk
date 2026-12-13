from sim import Backend, Sim, make_corpus, query_key, search


def test_query_key_ignores_case_order_punctuation_and_duplicates():
    assert query_key("Distributed Caching!") == query_key("caching distributed")
    assert query_key("cache cache raft") == query_key("raft cache")
    assert query_key("raft") != query_key("paxos")


def test_search_is_deterministic_and_key_dependent():
    corpus = make_corpus(100)
    assert search(corpus, "raft") == search(corpus, "raft")
    assert search(corpus, "raft") != search(corpus, "paxos")
    assert len(search(corpus, "raft", top=5)) == 5


def test_sim_runs_events_in_time_order_and_fifo_on_ties():
    sim, seen = Sim(), []
    sim.at(2.0, seen.append, "c")
    sim.at(1.0, seen.append, "a")
    sim.at(1.0, seen.append, "b")
    sim.run()
    assert seen == ["a", "b", "c"]
    assert sim.now == 2.0


def test_sim_run_until_stops_before_later_events():
    sim, seen = Sim(), []
    sim.at(1.0, seen.append, "early")
    sim.at(5.0, seen.append, "late")
    sim.run(until=2.0)
    assert seen == ["early"]


def test_backend_paced_calls_have_no_violations():
    sim = Sim()
    backend = Backend(sim, make_corpus(50))
    for i in range(3):
        sim.at(i * 3.0, backend.call, f"q{i}", lambda r: None)
    sim.run()
    assert backend.calls == 3
    assert backend.overlap_violations == 0
    assert backend.pacing_violations == 0


def test_backend_counts_overlap_and_pacing_violations():
    sim = Sim()
    backend = Backend(sim, make_corpus(50))
    sim.at(0.0, backend.call, "a", lambda r: None)
    sim.at(0.5, backend.call, "b", lambda r: None)  # first still in flight, too soon
    sim.run()
    assert backend.overlap_violations == 1
    assert backend.pacing_violations == 1


def test_backend_returns_the_deterministic_result():
    sim, got = Sim(), []
    corpus = make_corpus(50)
    backend = Backend(sim, corpus)
    sim.at(0.0, backend.call, "raft", got.append)
    sim.run()
    assert got == [search(corpus, "raft")]


# ---- T1: versioned corpus and seeded latency jitter (contract section 4) ----


def test_search_version_zero_equals_the_old_ranking():
    corpus = make_corpus(100)
    assert search(corpus, "raft", version=0) == search(corpus, "raft")


def test_search_changes_after_a_version_bump_and_stays_deterministic():
    corpus = make_corpus(100)
    assert search(corpus, "raft", version=1) != search(corpus, "raft", version=0)
    assert search(corpus, "raft", version=1) == search(corpus, "raft", version=1)
    assert search(corpus, "raft", version=2) != search(corpus, "raft", version=1)


def _latencies(seed, jitter, n=8):
    sim, got = Sim(), []
    backend = Backend(sim, make_corpus(50), latency=1.0, jitter=jitter, seed=seed)
    for i in range(n):
        sim.at(i * 3.0, backend.call, f"q{i}", lambda r, i=i: got.append(round(sim.now - i * 3.0, 9)))
    sim.run()
    return got


def test_same_seed_gives_the_same_latencies_and_another_seed_does_not():
    assert _latencies(7, 0.5) == _latencies(7, 0.5)
    assert _latencies(7, 0.5) != _latencies(8, 0.5)


def test_jitter_stays_within_the_band_and_zero_jitter_is_the_fixed_latency():
    assert all(0.5 - 1e-9 <= x <= 1.5 + 1e-9 for x in _latencies(3, 0.5, n=40))
    assert _latencies(3, 0.0) == [1.0] * 8


def test_backend_version_rises_on_schedule_and_results_follow_it():
    sim, got = Sim(), []
    corpus = make_corpus(50)
    backend = Backend(sim, corpus, version_every=10.0)
    assert backend.corpus_version() == 0
    sim.at(0.0, backend.call, "raft", got.append)
    sim.at(25.0, backend.call, "raft", got.append)  # two bumps later: version 2
    sim.run()
    assert [r.corpus_version for r in got] == [0, 2]
    assert got[0] == search(corpus, "raft", version=0)
    assert got[1] == search(corpus, "raft", version=2)
    assert got[0] != got[1]


def test_backend_without_version_every_never_bumps():
    sim = Sim()
    backend = Backend(sim, make_corpus(10))
    sim.run(until=1000.0)
    sim.now = 1000.0
    assert backend.corpus_version() == 0
