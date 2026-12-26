"""The Clopper-Pearson exact lower bound on a success rate (ruling D6).

Implemented here on the standard library rather than imported from SciPy. The
core has no runtime dependencies, and one function is not worth adding a
compiled stack to the image and the lock. The bound is defined by a binomial
tail, which the tests check in exact rational arithmetic. Here the tail is
computed as the regularized incomplete beta function it equals, in O(sqrt(n))
per evaluation rather than a sum of n terms.
"""

from __future__ import annotations

import math
import statistics

_STANDARD_NORMAL = statistics.NormalDist()

#: Relative amount the bound is shaded down by, so float error errs toward failing.
#: One part in a billion: far above the arithmetic's error, far below any
#: difference a threshold could mean.
_MARGIN = 1e-9

#: The continued fraction stops once a term moves it by less than this, relatively.
#: Loose enough that rounding cannot keep it from stopping, and still five orders
#: of magnitude below `_MARGIN`.
_EPSILON = 1e-14


#: Relative bracket tolerance before applying `_MARGIN`. Six orders of magnitude
#: tighter than `_MARGIN` so the shaded bound stays strictly monotone in `confidence`.
_TOLERANCE = 1e-15


def clopper_pearson_lower(successes: int, episodes: int, *, confidence: float = 0.95) -> float:
    """Lower endpoint of the two-sided Clopper-Pearson interval at `confidence`.

    For k successes in n episodes this is the p_L that solves
    P(X >= k | n, p_L) = (1 - confidence) / 2, and 0 when k = 0. At the default
    it is the lower end of the exact 95% interval, so the probability that the
    true rate is below it is at most 2.5%.

    Closed forms handle the endpoints k = 1 and k = n directly. Interior cases
    use safeguarded Newton-Raphson with the exact beta density derivative, then
    shade the lower bracket down by `_MARGIN`. Float error in the target and the
    tail (about 1e-15 relative at n = 1, growing with n) could otherwise overstate
    the bound in its last digits; shading by a margin far above that error means
    rounding can only understate the bound, so a gate never passes on a rounding
    error.
    """
    if isinstance(confidence, bool) or not 0.0 < confidence < 1.0:
        raise ValueError(f"confidence must be in (0, 1), got {confidence}")
    if isinstance(episodes, bool) or episodes < 0:
        raise ValueError(f"episodes must be non-negative, got {episodes}")
    if isinstance(successes, bool) or not 0 <= successes <= episodes:
        raise ValueError(f"successes must be in [0, {episodes}], got {successes}")
    if successes == 0:
        return 0.0

    target = (1.0 - confidence) / 2.0
    if successes == episodes:
        return math.exp(math.log(target) / episodes) * (1.0 - _MARGIN)
    if successes == 1:
        return -math.expm1(math.log1p(-target) / episodes) * (1.0 - _MARGIN)

    # P(X >= k | n, p) = I_p(a, b), the regularized incomplete beta, with a = k, b = n - k + 1.
    a, b = float(successes), float(episodes - successes + 1)
    log_beta = math.lgamma(a) + math.lgamma(b) - math.lgamma(a + b)
    switch = (a + 1.0) / (a + b + 2.0)

    def upper_tail_and_deriv(p: float) -> tuple[float, float]:
        front = math.exp(a * math.log(p) + b * math.log1p(-p) - log_beta)
        deriv = front / (p * (1.0 - p))
        if p > switch:
            # The continued fraction converges fast only below `switch`; use symmetry.
            return 1.0 - front * _continued_fraction(b, a, 1.0 - p) / b, deriv
        return front * _continued_fraction(a, b, p) / a, deriv

    # The tail rises with p from 0 at p = 0 to 1 at p = 1. Invariant: the tail at
    # `low` is below the target and the tail at `high` is not.
    low, high = 0.0, 1.0
    # Seed from the Wilson score lower bound so Newton converges in 2-4 evaluations.
    # Use inv_cdf(target) (in (0, 0.5)) rather than inv_cdf(1 - target) so extreme
    # confidence values near 1.0 never round 1 - target to 1.0.
    z = -_STANDARD_NORMAL.inv_cdf(target)
    z2 = z * z
    n = float(episodes)
    p_hat = a / n
    wilson = (p_hat + 0.5 * z2 / n - z * math.sqrt((p_hat * (1.0 - p_hat) + 0.25 * z2 / n) / n)) / (
        1.0 + z2 / n
    )
    p = min(max(wilson, 1e-12), 1.0 - 1e-12)
    while True:
        tail, deriv = upper_tail_and_deriv(p)
        if tail < target:
            low = p
        else:
            high = p
        if high - low <= low * _TOLERANCE:
            return low * (1.0 - _MARGIN)
        if deriv > 0.0 and low < (candidate := p - (tail - target) / deriv) < high:
            p = candidate
        else:
            p = (low + high) * 0.5


def _continued_fraction(a: float, b: float, x: float) -> float:
    """The continued fraction of I_x(a, b), by Lentz's modified method.

    Only called with x below (a + 1) / (a + b + 2), where it converges in
    O(sqrt(max(a, b))) terms.
    """
    c = 1.0
    d = 1.0 / (1.0 - (a + b) * x / (a + 1.0))
    h = d
    m = 0
    while True:
        m += 1
        m2 = 2 * m
        step = m * (b - m) * x / ((a - 1.0 + m2) * (a + m2))
        d = 1.0 / (1.0 + step * d)
        c = 1.0 + step / c
        h *= d * c
        step = -(a + m) * (a + b + m) * x / ((a + m2) * (a + 1.0 + m2))
        d = 1.0 / (1.0 + step * d)
        c = 1.0 + step / c
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < _EPSILON:
            return h
