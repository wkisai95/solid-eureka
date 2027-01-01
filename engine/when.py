"""When it pays to make the split again.

How fast a choice ages: the split of K pools made at every hour of the history, with the fees, the incentives and the
votes there really were after it, next to the average vote of the same hours, from the first hours to a day after the
votes are free again. From that comes what it costs to wait once they are.

And whether the hour of the day matters: how much the splits made at each hour of the clock (in Rome) earned more or
less than the ones made in the 12 hours before and after. Some hour always looks better than the others, by chance
alone: `chance` is how often the same history, each four days of it turned by a number of hours at random, shows
differences as large.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np

from . import W
from . import learn as LN
from . import model as M

ROME = ZoneInfo("Europe/Rome")
K = 8                       # pools of the split
LATE = (1, 3, 6, 12, 24)    # hours of wait
AGES = (0, 6, 12, 24, 36, W, W + 24)
BLOCK = 96                  # hours turned together
DRAWS = 1000


def splits(ft, model, share, size, allowed=None, tune=None):
    """Every hour that has W + 24 hours after it: when it was, and what its split and the average vote earned in each
    of them, a dollar a vote. A pool that paid more than CAP times the average counts as if it had paid CAP (learn.py)."""
    st, long = ft.st, W + LATE[-1]
    F, at, made, mean = np.maximum(st.F, 0.0), [], [], []
    z = np.zeros((1, len(M.LEVERS))) if tune is None else np.asarray(tune, float)[None]
    for c in range(M.WARMUP, ft.T - long + 1):
        if (st.V[:, c] > 0).sum() < 20:
            continue
        m = M.moment(ft, share, c)
        fees, inc = M.bend(model, m, share, z)
        pay, others = (fees + inc)[0], np.maximum(m["votes"], 1.0)
        worth = pay / (others + size / 20) * ((m["votes"] > 0) & (True if allowed is None else allowed))
        i = np.argsort(-worth, kind="stable")[:LN.LIVE]
        i = i[worth[i] > 0]
        hours = slice(c, c + long)
        average = (F[:, hours] + st.I[:, hours]).sum(0) / np.maximum(st.V[:, hours].sum(0), 1.0)
        if len(i) < K or not average[:W].sum() > 0:
            continue
        j, x = LN.split_many(pay[None, i], others[i], size, K)
        j, x = i[j[0]], x[0][:, None]
        paid = (F[j, c:c + W] / (st.V[j, c:c + W] + share)).sum(1) / average[:W].sum()
        got = F[j, hours] * np.minimum(1.0, LN.CAP / np.maximum(paid, 1e-9))[:, None] + st.I[j, hours]
        at.append(st.ts(c))
        made.append((got / np.maximum(st.V[j, hours] + x, 1e-9) * x).sum(0) / size)
        mean.append(average)
    return np.array(at, dtype=np.int64), np.array(made), np.array(mean)


def clock(at, y):
    """Percent more or less that y makes at each hour of the clock, neighbours included, and how often chance does as
    much. at: whole hours, in order; y: what the split made at each earned."""
    grid = np.arange(at[0], at[-1] + 1, 3600)
    y = np.interp(grid, at, y)
    day = np.ones(25)
    day[[0, -1]] = 0.5                                  # the 24 hours around each, half of the two ends
    rest = y - np.convolve(y, day, "same") / np.convolve(np.ones(len(y)), day, "same")
    hour = np.array([datetime.fromtimestamp(int(t), ROME).hour for t in grid])
    far = np.abs(np.arange(24)[:, None] - np.arange(24)[None])
    near = np.exp(-0.5 * (np.minimum(far, 24 - far) / 1.5) ** 2)
    near /= near.sum(1, keepdims=True)

    def profile(h):
        return near @ (np.bincount(h, rest, 24) / np.maximum(np.bincount(h, minlength=24), 1))

    def size(p):
        return float(np.sqrt(((p - p.mean()) ** 2).mean()))
    seen, rng, block = profile(hour), np.random.default_rng(0), np.arange(len(y)) // BLOCK
    turned = [size(profile((hour + rng.integers(0, 24, block[-1] + 1)[block]) % 24)) for _ in range(DRAWS)]
    return 100 * seen / y.mean(), float(np.mean(np.array(turned) >= size(seen)))


def when(ft, model, share, size, allowed=None, tune=None):
    """What the page says about it: for each stretch of AGES how many times the average vote the split earned, what part
    of a round is lost by waiting LATE hours, percent more or less by the hour of the clock, and its chance."""
    at, made, mean = splits(ft, model, share, size, allowed, tune)
    if len(at) < 14 * 24:
        return None

    def times(a, b):
        return float(made[:, a:b].sum() / mean[:, a:b].sum())
    hours, chance = clock(at, made[:, :W].sum(1) / mean[:, :W].sum(1))
    return {"n": len(at), "from": int(at[0]), "k": K, "ages": [[a, b, round(times(a, b), 3)] for a, b in zip(AGES, AGES[1:])],
            "wait": [[w, round(1 - times(0, W + w) / times(0, W), 4)] for w in LATE],
            "hours": [round(float(x), 2) for x in hours], "chance": round(chance, 3)}
