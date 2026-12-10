"""The gateway's queue and its three orders (contract section 5, `RD_QUEUE_POLICY`).

All three are one structure: requests wait in lanes and `popleft` takes one request from each lane in
turn. `fifo` has a single lane, so it is plain first in, first out. `round_robin` has one lane per job
(one request per job in turn). `fair_user` has one lane per user (one request per user in turn; the
setting for the public service). A request that comes back for a retry joins the back of its lane.
"""
from __future__ import annotations

from collections import deque
from typing import Callable, Hashable

from researchdesk import contracts as c


class LaneQueue:
    def __init__(self, lane_of: Callable[[object], Hashable]):
        self._lane_of = lane_of
        self._lanes: dict[Hashable, deque] = {}
        self._turns: deque[Hashable] = deque()  # lanes with something waiting, in the order they get a turn
        self._size = 0

    def __len__(self) -> int:
        return self._size

    def append(self, item) -> None:
        lane = self._lane_of(item)
        if lane not in self._lanes:
            self._lanes[lane] = deque()
            self._turns.append(lane)
        self._lanes[lane].append(item)
        self._size += 1

    def popleft(self):
        lane = self._turns.popleft()
        item = self._lanes[lane].popleft()
        if self._lanes[lane]:
            self._turns.append(lane)  # it has more waiting: back of the line for its next turn
        else:
            del self._lanes[lane]
        self._size -= 1
        return item


def make_queue(policy: str) -> LaneQueue:
    """The queue for an `RD_QUEUE_POLICY` value; items are gateway requests with a `.req` DispatchRequest."""
    if policy == c.QueuePolicy.FIFO.value:
        return LaneQueue(lambda p: None)
    if policy == c.QueuePolicy.ROUND_ROBIN.value:
        return LaneQueue(lambda p: p.req.job_id or p.req.trace_id)  # no job id (Mode B search): its own trace
    if policy == c.QueuePolicy.FAIR_USER.value:
        return LaneQueue(lambda p: p.req.user)
    raise ValueError(f"unknown queue policy {policy!r}")
