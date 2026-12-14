"""POST /jobs survives one connection the server closed while it sat idle (harness/replay.py: post_job)."""
import httpx
import pytest

from harness.replay import post_job

BODY = {"job_id": "r1-j0"}


def client(*steps):
    """A client whose transport plays `steps` in order: an exception to raise, or a (status, json) reply."""
    steps = list(steps)

    def handler(request):
        step = steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return httpx.Response(step[0], json=step[1])

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_a_normal_post_returns_the_job_id():
    assert post_job(client((200, {"job_id": "r1-j0"})), "http://api", BODY) == "r1-j0"


def test_a_closed_connection_is_retried_once():
    c = client(httpx.RemoteProtocolError("Server disconnected"), (200, {"job_id": "r1-j0"}))
    assert post_job(c, "http://api", BODY) == "r1-j0"


def test_a_409_after_a_retry_means_the_first_attempt_arrived():
    c = client(httpx.RemoteProtocolError("Server disconnected"), (409, {"detail": "exists"}))
    assert post_job(c, "http://api", BODY) == "r1-j0"


def test_a_409_on_the_first_attempt_is_still_an_error():
    with pytest.raises(httpx.HTTPStatusError):
        post_job(client((409, {"detail": "exists"})), "http://api", BODY)


def test_two_closed_connections_in_a_row_fail():
    c = client(httpx.RemoteProtocolError("a"), httpx.RemoteProtocolError("b"))
    with pytest.raises(httpx.RemoteProtocolError):
        post_job(c, "http://api", BODY)
