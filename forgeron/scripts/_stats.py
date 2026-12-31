"""Small-sample statistics for forgeron scripts (standard library only).

Skill evals rarely exceed a dozen cases: every average comes with an interval,
and a difference is compared with what chance alone would give, so that luck is
not reported as progress. Not meant to be run directly.
"""
from __future__ import annotations

import math
import random
import statistics

# Student's t, 97.5 %, for 1 to 30 degrees of freedom
_T975 = (12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160, 2.145, 2.131, 2.120, 2.110, 2.101,
         2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042)
EXACT_UP_TO = 15    # every combination of signs is tried up to this many values


def wilson(successes: int, n: int, z: float = 1.96) -> tuple:
    """95 % interval of a success rate; sound even with few trials."""
    if n <= 0:
        return (0.0, 1.0)
    p = successes / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    low = 0.0 if successes == 0 else max(0.0, centre - half)
    high = 1.0 if successes == n else min(1.0, centre + half)
    return (round(low, 3), round(high, 3))


def describe(values: list) -> dict:
    """mean, stddev, min, max and n; None everywhere when there is no value."""
    vals = [float(v) for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
    if not vals:
        return {"mean": None, "stddev": None, "min": None, "max": None, "n": 0}
    return {"mean": round(statistics.mean(vals), 4), "stddev": round(statistics.stdev(vals), 4) if len(vals) > 1 else None,
            "min": round(min(vals), 4), "max": round(max(vals), 4), "n": len(vals)}


def sign_test(wins: int, losses: int) -> float:
    """Probability of a result at least this one-sided if both sides were equal (exact, two-sided)."""
    n = wins + losses
    return min(1.0, 2 * sum(math.comb(n, k) for k in range(min(wins, losses) + 1)) / 2 ** n)


def sign_flip(values: list, draws: int = 20000, seed: int = 7) -> float:
    """Probability of an average at least this far from 0 if each gain could as well have been a loss (two-sided).

    Takes the size of each gain into account, unlike sign_test. Below 6 values
    other than 0 it can never go under 5 %: more cases are needed, not more runs.
    Gains cut at 4 digits would tell equal sums apart (thirds), and make luck look rare.
    """
    vals = [v for v in values if v]
    seen = abs(sum(vals)) - 1e-9
    if len(vals) <= EXACT_UP_TO:
        sums = [0.0]
        for v in vals:
            sums = [s + v for s in sums] + [s - v for s in sums]
        return sum(abs(s) >= seen for s in sums) / len(sums)
    rng = random.Random(seed)
    hits = sum(abs(sum(v if rng.random() < 0.5 else -v for v in vals)) >= seen for _ in range(draws))
    return (hits + 1) / (draws + 1)


def mean_interval(values: list, low: float = -1.0, high: float = 1.0) -> tuple | None:
    """95 % interval of a mean (Student), cut to [low, high]. None below 3 values."""
    n = len(values)
    if n < 3:
        return None
    t = _T975[n - 2] if n - 2 < len(_T975) else 1.96 + 2.4 / (n - 1)
    mean, half = statistics.fmean(values), t * statistics.stdev(values) / math.sqrt(n)
    return (round(max(low, mean - half), 4), round(min(high, mean + half), 4))
