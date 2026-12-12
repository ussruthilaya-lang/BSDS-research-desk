"""Toy discrete-event simulation core (preliminary results only).

Time is simulated, so a "minute" of traffic runs in milliseconds. This is NOT the
real service: the real gateway/simulator live under src/researchdesk/.
"""
import hashlib
import heapq
import itertools
import random
import re
from dataclasses import dataclass


def query_key(query: str) -> str:
    """Normalize a query so equivalent searches share one key.

    Lowercase, keep alphanumeric words, drop duplicates, sort. Deliberately lossy
    ("caching distributed" == "Distributed Caching!"); fine for a toy.
    """
    words = re.findall(r"[a-z0-9]+", query.lower())
    return " ".join(sorted(set(words)))


class Sim:
    """Minimal event loop driven by a simulated clock."""

    def __init__(self):
        self.now = 0.0
        self._events = []
        self._tiebreak = itertools.count()  # keeps same-time events in FIFO order

    def at(self, t, fn, *args):
        heapq.heappush(self._events, (t, next(self._tiebreak), fn, args))

    def after(self, delay, fn, *args):
        self.at(self.now + delay, fn, *args)

    def run(self, until=None):
        while self._events:
            t, _, fn, args = self._events[0]
            if until is not None and t > until:
                break
            heapq.heappop(self._events)
            self.now = t
            fn(*args)


@dataclass(frozen=True)
class Paper:
    id: int
    title: str


def make_corpus(n_papers: int = 200) -> list[Paper]:
    return [Paper(i, f"Synthetic paper {i}") for i in range(n_papers)]


def search(corpus: list[Paper], key: str, top: int = 5, version: int = 0) -> tuple[int, ...]:
    """Deterministic ranked results: the same key and version always return the same papers.

    Version 0 hashes `key|paper_id`, exactly as before the corpus could change. From version 1 on
    the version joins the hash (`key|version|paper_id`), so a bump changes the results
    (docs/contracts.md section 4).
    """

    def score(paper: Paper) -> str:
        if version == 0:
            return hashlib.sha256(f"{key}|{paper.id}".encode()).hexdigest()
        return hashlib.sha256(f"{key}|{version}|{paper.id}".encode()).hexdigest()

    return tuple(p.id for p in sorted(corpus, key=score)[:top])


class Served(tuple):
    """The paper ids a search returned, tagged with the provider call that produced them.

    Equal to a plain tuple of ids, so comparisons with `search()` still work. The tag is how
    wasted_calls (docs/contracts.md section 12) tells which calls an on-time brief actually used; it
    survives the cache and merging because they hand on the same object.
    """

    call_id: int
    corpus_version: int

    def __new__(cls, ids, call_id: int, corpus_version: int = 0):
        obj = super().__new__(cls, ids)
        obj.call_id = call_id
        obj.corpus_version = corpus_version
        return obj


class Backend:
    """arXiv-like provider.

    Limits: one call in flight, and call *starts* at least `pacing` seconds apart.
    The backend never refuses a call; it counts violations so a buggy gateway is
    caught instead of silently trusted.

    `jitter` makes each latency `latency * (1 + u)`, u uniform in +-jitter, drawn from a generator
    seeded with `seed` (0 = fixed latency, the old behaviour). `version_every` bumps the corpus
    version by 1 every that many simulated seconds (0 = never). Both are in docs/contracts.md section 4.
    """

    def __init__(self, sim: Sim, corpus: list[Paper], pacing=3.0, latency=1.0, jitter=0.0, seed=0,
                 version_every=0.0):
        self.sim = sim
        self.corpus = corpus
        self.pacing = pacing
        self.latency = latency
        self.jitter = jitter
        self.version_every = version_every
        self._rng = random.Random(seed)
        self.in_flight = 0
        self.last_start = None
        self.calls = 0
        self.overlap_violations = 0
        self.pacing_violations = 0

    def corpus_version(self) -> int:
        """The corpus version now: it rises by 1 every `version_every` simulated seconds."""
        if self.version_every <= 0:
            return 0
        return int(self.sim.now // self.version_every)

    def _draw_latency(self) -> float:
        if self.jitter <= 0:
            return self.latency
        return self.latency * (1 + self._rng.uniform(-self.jitter, self.jitter))

    def call(self, key: str, on_done) -> None:
        if self.in_flight >= 1:
            self.overlap_violations += 1
        if self.last_start is not None and self.sim.now - self.last_start < self.pacing - 1e-9:
            self.pacing_violations += 1
        self.in_flight += 1
        self.last_start = self.sim.now
        self.calls += 1
        # the provider reads the corpus when the call starts, so the version is fixed here
        self.sim.after(self._draw_latency(), self._finish, key, on_done, self.calls, self.corpus_version())

    def _finish(self, key: str, on_done, call_id: int, version: int = 0) -> None:
        self.in_flight -= 1
        on_done(Served(search(self.corpus, key, version=version), call_id, version))
