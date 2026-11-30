"""The pack bootstrap behind every interval in the G3 report."""

from statistics import fmean

import pytest

from tests.evals.stats import bootstrap_ci

PACKS = [1.0, 0.95, 0.9, 1.0, 0.8, 0.85, 1.0, 0.75, 0.9, 0.95]


def test_the_bootstrap_is_reproducible_with_a_seed() -> None:
    assert bootstrap_ci(PACKS, seed=3) == bootstrap_ci(PACKS, seed=3), "same seed, same interval"
    assert bootstrap_ci(PACKS, seed=3) != bootstrap_ci(PACKS, seed=4), "the seed drives the draws"


def test_the_interval_contains_the_mean() -> None:
    low, high = bootstrap_ci(PACKS)
    assert low < fmean(PACKS) < high, "the mean of the packs sits inside its own interval"
    assert min(PACKS) <= low and high <= max(PACKS), "a mean can't leave the range of the packs"


def test_one_pack_gives_a_zero_width_interval() -> None:
    assert bootstrap_ci([0.8]) == (0.8, 0.8), "resampling one pack always draws that pack"


def test_no_packs_is_an_error() -> None:
    with pytest.raises(ValueError, match="at least one pack"):
        bootstrap_ci([])
