"""Statistics for the paired note-blind design. Stdlib only."""

from __future__ import annotations

import math


def wilson_interval(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score interval for a binomial proportion.

    Preferred over the normal approximation here because the note-blind condition
    produces proportions close to 0 on several strata, where the Wald interval
    runs below zero and understates uncertainty.
    """
    if n == 0:
        return (0.0, 0.0)
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - margin), min(1.0, centre + margin))


def note_informativeness(acc_full: float, acc_blind: float) -> float | None:
    """How much of the achievable headroom above the model's own floor it captured.

        (acc_full - acc_blind) / (1 - acc_blind)

    This is the Cohen's-kappa style correction: 1.0 means the model got everything
    that was not already obtainable without the note; 0.0 means the note bought it
    nothing beyond guessing; negative means the note actively hurt.

    Returns None when the floor is 1.0 and the quantity is undefined.
    """
    if acc_blind >= 1.0:
        return None
    return (acc_full - acc_blind) / (1.0 - acc_blind)


def mcnemar_exact(both: int, only_full: int, only_blind: int, neither: int) -> dict:
    """Exact (binomial) McNemar test for two conditions on the same items.

    The paired design is what makes 30 items defensible: each item is its own
    control, so only the discordant pairs carry information. `only_full` is the
    count of items solved with the note but not without it; `only_blind` the
    reverse. Under the null that the note changes nothing, each discordant pair is
    a fair coin, so the p-value is a two-sided exact binomial test on
    `only_full` out of `only_full + only_blind`.

    A chi-square approximation is not used: with a 30-item sample the discordant
    count is routinely under 25, where the approximation is unreliable.
    """
    n_disc = only_full + only_blind
    if n_disc == 0:
        p = 1.0
    else:
        k = min(only_full, only_blind)
        tail = sum(math.comb(n_disc, i) for i in range(0, k + 1)) / (2 ** n_disc)
        p = min(1.0, 2 * tail)
    return {
        "contingency": {
            "both_correct": both,
            "full_only": only_full,
            "blind_only": only_blind,
            "neither": neither,
        },
        "n_discordant": n_disc,
        "p_value": p,
    }
