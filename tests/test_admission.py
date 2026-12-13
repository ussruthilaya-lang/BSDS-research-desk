"""The admission estimate (contract section 5): a pure function the gateway's POST /admit calls."""
import pytest

from researchdesk import contracts as c
from researchdesk.gateway import admission


def req(n=3, k=3, deadline_ms=60_000, hit=0.0, user="anon"):
    return c.AdmitRequest(job_id="j", n_subagents=n, k=k, deadline_ms=deadline_ms, expected_hit_rate=hit, user=user)


def test_estimate_is_calls_plus_calls_ahead_times_the_pacing_gap():
    s = c.Settings(pacing_ms=3000)
    assert admission.estimate_ms(req(), s, calls_ahead=0) == 27_000
    assert admission.estimate_ms(req(), s, calls_ahead=4) == 39_000


def test_the_expected_hit_rate_removes_calls():
    assert admission.estimate_ms(req(hit=0.5), c.Settings(), calls_ahead=0) == 13_500  # 4.5 calls x 3 s


def test_a_job_that_fits_is_admitted():
    result = admission.decide(req(deadline_ms=27_000), c.Settings(), calls_ahead=0)  # exactly fits
    assert result == c.AdmitResult(admitted=True, estimated_ms=27_000, reason=None)


def test_a_job_that_does_not_fit_is_rejected_with_the_estimate():
    result = admission.decide(req(deadline_ms=27_000), c.Settings(), calls_ahead=1)
    assert result == c.AdmitResult(admitted=False, estimated_ms=30_000, reason=c.DropReason.ADMISSION_REJECTED.value)


def test_the_estimate_rounds_up_so_it_is_never_optimistic():
    # 4.5 calls x 1000 ms pacing = 4500; a fractional call count must not round down to under the true need
    assert admission.estimate_ms(req(n=3, k=3, hit=0.55), c.Settings(pacing_ms=1001), calls_ahead=0) == 4055  # 4.05 x 1001 = 4054.05


def test_user_quota_rejects_a_job_that_needs_more_calls_than_the_user_may_make_before_the_deadline():
    # 8 calls a minute, 60 s deadline: 8 calls allowed; the job needs 9
    s = c.Settings(user_calls_per_min=8)
    result = admission.decide(req(deadline_ms=600_000), s, calls_ahead=0)  # the time fits easily
    assert result.admitted is True  # 80 calls allowed in 10 minutes
    result = admission.decide(req(deadline_ms=60_000), s, calls_ahead=0)
    assert result == c.AdmitResult(admitted=False, estimated_ms=27_000, reason=c.DropReason.USER_QUOTA.value)


def test_no_user_cap_means_no_quota_rejection():
    assert admission.decide(req(deadline_ms=30_000), c.Settings(user_calls_per_min=0), calls_ahead=0).admitted


def test_a_zero_deadline_is_rejected():
    assert not admission.decide(req(deadline_ms=0), c.Settings(), calls_ahead=0).admitted


@pytest.mark.parametrize("bad", [dict(n=0), dict(k=0), dict(hit=1.5), dict(hit=-0.1)])
def test_invalid_requests_raise(bad):
    with pytest.raises(ValueError):
        admission.decide(req(**bad), c.Settings(), calls_ahead=0)
