"""Provider simulator state (contract section 4), with no web framework in it so tests can drive it.

The provider never refuses a call for rate limits. It serves every call and counts two kinds of
violation, like the prototype's `Backend`: a call that starts while another is in flight (overlap),
and two starts closer than `RD_PACING_MS` (pacing). The counts must be 0 in every run.

Time: pacing and overlap are judged on this process's monotonic clock in real ms, so one clock
judges both starts. A simulated duration is multiplied by `RD_TIME_SCALE` only to sleep (section 2).

Pause windows (`FaultPlan.pause_windows_ms`): the contract does not say what they are measured
from, so here each `[start, end]` is in simulated ms **since the plan was set** by `POST /faults`.
A call that starts inside a window waits until the window ends, then runs with its normal latency.
"""
from __future__ import annotations

import random
import time
from dataclasses import dataclass
from typing import Callable

from sim import Paper, make_corpus, search  # prototype/sim.py: the same ranking as the old simulator

from researchdesk import contracts as c


@dataclass
class RunCounters:
    calls: int = 0
    overlap_violations: int = 0
    pacing_violations: int = 0


class ProviderState:
    def __init__(self, settings: c.Settings, mono_s: Callable[[], float] = time.monotonic):
        self.settings = settings
        self._mono_s = mono_s
        self.corpus: list[Paper] = make_corpus(settings.corpus_size)
        self._latency_rng = random.Random(settings.seed)  # jitter
        self._fault_rng = random.Random(settings.seed)  # injected errors
        self.runs: dict[str, RunCounters] = {}
        self.in_flight = 0
        self._last_start_ms: float | None = None
        self.version = 0  # the corpus version; the app writes it to rd:corpus_version
        self.faults = c.FaultPlan()
        self._faults_set_ms = self._now_ms()

    def _now_ms(self) -> float:
        return self._mono_s() * 1000

    def counters(self, run_id: str) -> RunCounters:
        return self.runs.setdefault(run_id, RunCounters())

    def start_call(self, run_id: str) -> list[str]:
        """Register a call start. Returns the violation kinds this start caused (usually none)."""
        now = self._now_ms()
        counters = self.counters(run_id)
        kinds: list[str] = []
        if self.in_flight >= 1:
            counters.overlap_violations += 1
            kinds.append("overlap")
        gap_needed = c.to_real_ms(self.settings.pacing_ms, self.settings.time_scale)
        if self._last_start_ms is not None and now - self._last_start_ms < gap_needed - 1e-6:
            counters.pacing_violations += 1
            kinds.append("pacing")
        self.in_flight += 1
        self._last_start_ms = now
        counters.calls += 1
        return kinds

    def finish_call(self) -> None:
        self.in_flight -= 1

    def latency_sim_ms(self) -> float:
        """RD_PROVIDER_LATENCY_MS x (1 + u), u uniform in +-jitter, then x the plan's slowdown."""
        s = self.settings
        base = s.provider_latency_ms
        if s.provider_latency_jitter > 0:
            base *= 1 + self._latency_rng.uniform(-s.provider_latency_jitter, s.provider_latency_jitter)
        return base * self.faults.slowdown

    def inject_error(self) -> bool:
        return self.faults.error_rate > 0 and self._fault_rng.random() < self.faults.error_rate

    def pause_wait_sim_ms(self) -> float:
        """Simulated ms a call starting now must wait because it falls in a pause window (0 if none)."""
        elapsed = c.to_sim_ms(self._now_ms() - self._faults_set_ms, self.settings.time_scale)
        for start, end in self.faults.pause_windows_ms:
            if start <= elapsed < end:
                return end - elapsed
        return 0.0

    def set_faults(self, plan: c.FaultPlan) -> None:
        self.faults = plan
        self._faults_set_ms = self._now_ms()

    def results(self, key: str, version: int) -> list[int]:
        return list(search(self.corpus, key, version=version))

    def reset(self, run_id: str) -> None:
        """Start of a run: zero its counters, forget the last start, and return to corpus version 0."""
        self.runs[run_id] = RunCounters()
        self._last_start_ms = None
        self.version = 0
