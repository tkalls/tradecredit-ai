"""Intervals that respect how eval data is clustered.

Fields from one pack share a layout and a run, so they aren't independent results. The unit
of resampling is therefore the pack: an interval over fields would be far too narrow.
"""

import random
from collections.abc import Sequence
from statistics import fmean


def bootstrap_ci(
    per_pack_values: Sequence[float], iterations: int = 2000, seed: int = 0
) -> tuple[float, float]:
    """95% interval for the mean of per-pack values.

    Draw as many packs as there are, with replacement, and take the mean; do that `iterations`
    times; the interval is the 2.5th and 97.5th percentiles of those means. A fixed seed makes
    the same data give the same interval.
    """
    if not per_pack_values:
        raise ValueError("bootstrap_ci needs at least one pack")
    rng = random.Random(seed)  # noqa: S311 - reproducible resampling, not security
    size = len(per_pack_values)
    means = sorted(fmean(rng.choices(per_pack_values, k=size)) for _ in range(iterations))
    last = iterations - 1
    return means[round(0.025 * last)], means[round(0.975 * last)]
