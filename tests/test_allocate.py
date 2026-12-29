"""The split is the best one: python tests/test_allocate.py

On small random markets it tries every set of pools with a general numeric solver and compares.
"""
import itertools
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from engine import allocate as AL      # noqa: E402


def water(p, o, size, top):
    """The best split of a set by bisection on what the last vote earns."""
    if top * len(p) <= size:
        return np.full(len(p), size / len(p))
    lo, hi = 1e-18, float((p / o).max())
    for _ in range(200):
        mid = (lo * hi) ** .5
        if np.clip(np.sqrt(p * o / mid) - o, 0, top).sum() > size:
            lo = mid
        else:
            hi = mid
    return np.clip(np.sqrt(p * o / hi) - o, 0, top)


def main():
    rng = np.random.default_rng(3)
    for _ in range(3000):                       # one set
        n = int(rng.integers(1, 15))
        p, o, size = np.exp(rng.normal(5, 2, n)), np.exp(rng.normal(12, 2, n)), np.exp(rng.normal(12, 1))
        top = size * rng.choice([1.0, .5, .3, .2])
        x, y = AL.fill(p, o, size, top), water(p, o, size, top)
        assert abs(x.sum() / size - 1) < 1e-9
        assert AL.earned(p, o, x).sum() > AL.earned(p, o, y).sum() * (1 - 1e-6)
    gaps = []
    for _ in range(250):                        # every set
        n, k = int(rng.integers(4, 13)), int(rng.integers(1, 5))
        o = np.exp(rng.normal(12, 1.5, n))
        p, size = o * 4e-4 * np.exp(rng.normal(0, .4, n)), np.exp(rng.normal(12, 1))
        top = size * max(1 / k, rng.choice([1.0, .5, .4]))
        _, mine = AL.best_set(p, o, size, k, top if top < size else None)
        need = min(n, max(1, int(np.ceil(size / top - 1e-9))))
        best = max(AL.earned(p[list(s)], o[list(s)], water(p[list(s)], o[list(s)], size, top)).sum()
                   for m in range(need, min(n, max(k, need)) + 1) for s in itertools.combinations(range(n), m))
        gaps.append(mine / best)
    print(f"250 markets: the split earns {np.mean(gaps):.6f} of the best on average, {min(gaps):.6f} at worst")
    assert np.mean(gaps) > 0.9999 and min(gaps) > 0.995
    s = AL.allocate([100, 90, 0], [1e5, 1e5, 1e5], ["a", "b", "a"], 1e5, allowed=np.array([True, True, True]))
    assert s.sum() == 100 and s[2] == 0
    assert AL.allocate([0, 0], [1, 1], ["a", "a"], 1e5).sum() == 0


if __name__ == "__main__":
    main()
