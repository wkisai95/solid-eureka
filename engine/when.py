"""When it pays to make the split again.

How fast a choice ages: the split of K pools made at every hour of the history, with the fees, the incentives and the
votes there really were after it, next to the average vote of the same hours, from the first hours to a day after the
votes are free again. From that comes what it costs to wait once they are.

And whether the hour of the day matters: how much the splits made at each hour of the clock (in Rome) earned more or
less than the ones made in the 12 hours before and after. Some hour always looks better than the others, by chance
alone: `chance` is how often the same history, each four days of it turned by a number of hours at random, shows
differences as large.

And how the stakes of a wallet should move: all together to the same pools, each to pools of its own, or each to pools
of its own APART hours after the one before. The pools paid best take few votes and do not stay the best for long, so
votes that move a part at a time, and not all to the same pools, find more of them (apart).
"""
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np

from . import W
from . import allocate as AL
from . import learn as LN
from . import model as M

ROME = ZoneInfo("Europe/Rome")
K = AL.POOLS                # pools of the split
LATE = (1, 3, 6, 12, 24)    # hours of wait
AGES = (0, 6, 12, 24, 36, W, W + 24)
BLOCK = 96                  # hours turned together
DRAWS = 1000
STAKES = ((0.5, 0.5), (0.9, 0.1), (1 / 3, 1 / 3, 1 / 3))      # how a wallet may divide its votes: two alike, a big one
                            # and a small one, three alike
APART = 12                  # hours between the moves of two stakes
STARTS = 4                  # hours between two of the starts tried


def expected(ft, model, share, tune=None):
    """What every pool was expected to pay, as the splits see it, at every hour from WARMUP on: [hour, pool]."""
    z = np.zeros((1, len(M.LEVERS))) if tune is None else np.asarray(tune, float)[None]
    out = np.zeros((max(0, ft.T - M.WARMUP), len(ft.st.keys)))
    for c in range(M.WARMUP, ft.T):
        if (ft.st.V[:, c] > 0).sum() >= 20:
            out[c - M.WARMUP] = sum(x[0] for x in M.bend(model, M.moment(ft, share, c), share, z))
    return out


def splits(ft, pay, share, size, allowed=None):
    """Every hour that has W + 24 hours after it: when it was, and what its split and the average vote earned in each
    of them, a dollar a vote. pay: expected(). A pool that paid more than CAP times the average counts as if it had paid
    CAP (learn.py)."""
    st, long = ft.st, W + LATE[-1]
    F, at, made, mean = np.maximum(st.F, 0.0), [], [], []
    for c in range(M.WARMUP, ft.T - long + 1):
        votes, due = st.V[:, c], pay[c - M.WARMUP]
        if not due.any():
            continue
        others = np.maximum(votes, 1.0)
        worth = due / (others + size / 20) * ((votes > 0) & (True if allowed is None else allowed))
        i = np.argsort(-worth, kind="stable")
        i = AL.apart(i[worth[i] > 0], st.kin)[:LN.LIVE]
        hours = slice(c, c + long)
        average = (F[:, hours] + st.I[:, hours]).sum(0) / np.maximum(st.V[:, hours].sum(0), 1.0)
        if len(i) < K or not average[:W].sum() > 0:
            continue
        j, x = LN.split_many(due[None, i], others[i], size, K)
        j, x = i[j[0]], x[0][:, None]
        paid = (F[j, c:c + W] / (st.V[j, c:c + W] + share)).sum(1) / average[:W].sum()
        got = F[j, hours] * np.minimum(1.0, LN.CAP / np.maximum(paid, 1e-9))[:, None] + st.I[j, hours]
        at.append(st.ts(c))
        made.append((got / np.maximum(st.V[j, hours] + x, 1e-9) * x).sum(0) / size)
        mean.append(average)
    return np.array(at, dtype=np.int64), np.array(made), np.array(mean)


def pick(pay, votes, mine, size, allowed=None, kin=None):
    """The split of one stake, K pools at most: its votes in every pool. mine: the votes the other stakes of the wallet
    have in each; what a new vote takes from them does not count."""
    others = np.maximum(votes, 1.0) + mine
    pay = pay * np.maximum(votes, 1.0) / others * ((votes > 0) & (True if allowed is None else allowed))
    i = np.argsort(-pay / (others + size / 20), kind="stable")
    i = AL.apart(i[pay[i] > 0], kin)[:LN.LIVE]
    out = np.zeros(len(pay))
    if len(i) >= K:
        j, x = LN.split_many(pay[None, i], others[i], size, K)
        out[i[j[0]]] = x[0]
    return out


def wallet(st, pay, sizes, later, start, end, allowed=None):
    """What the stakes of a wallet earned together in each hour from column `start` to `end`. At first all of them move,
    the biggest before; then each again every W hours, the second `later` hours after the first, the third `later`
    after the second. pay: expected()."""
    sizes, R = sorted(sizes, reverse=True), np.maximum(st.F, 0.0) + st.I
    X, got = np.zeros((len(sizes), len(st.keys))), np.zeros(end - start)
    moves = sorted([(start, k) for k in range(len(sizes))]
                   + [(c, k) for k in range(len(sizes)) for c in range(start + W + later * k, end, W)])
    for n, (c, k) in enumerate(moves):
        X[k] = 0.0
        X[k] = pick(pay[c - M.WARMUP], st.V[:, c], X.sum(0), sizes[k], allowed, st.kin)
        to = moves[n + 1][0] if n + 1 < len(moves) else end
        x = X.sum(0)
        i = np.flatnonzero(x)
        got[c - start:to - start] = (R[i, c:to] * x[i, None] / np.maximum(st.V[i, c:to] + x[i, None], 1e-9)).sum(0)
    return got


def apart(ft, pay, size, allowed=None):
    """What a wallet of `size` votes gains by not moving all of them together to the same pools. For each way to divide
    it in STAKES: [the parts, percent more with the stakes moving together but each to pools of its own, percent more
    when they move APART hours one from the other, the same in the worse half of the history]. An average of the starts
    tried, one every STARTS hours."""
    st, end, half, out = ft.st, ft.T, (M.WARMUP + ft.T) // 2, []
    starts = range(M.WARMUP, M.WARMUP + W, STARTS)

    def made(parts, later):
        g = [wallet(st, pay, [size * p for p in parts], later, s, end, allowed) for s in starts]
        return np.array([[x.sum() / len(x), x[:half - s].mean(), x[half - s:].mean()] for s, x in zip(starts, g)]).mean(0)
    whole = made((1.0,), 0)
    for parts in STAKES:
        same, spaced = made(parts, 0) / whole - 1, made(parts, APART) / whole - 1
        out.append([[round(p, 3) for p in parts], *(round(100 * float(x), 2) for x in (same[0], spaced[0], spaced[1:].min()))])
    return out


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
    of a round is lost by waiting LATE hours, percent more or less by the hour of the clock, and its chance; then what the
    stakes of a wallet gain by moving one at a time (apart)."""
    pay = expected(ft, model, share, tune)
    at, made, mean = splits(ft, pay, share, size, allowed)
    if len(at) < 14 * 24:
        return None

    def times(a, b):
        return float(made[:, a:b].sum() / mean[:, a:b].sum())
    hours, chance = clock(at, made[:, :W].sum(1) / mean[:, :W].sum(1))
    return {"n": len(at), "from": int(at[0]), "k": K, "ages": [[a, b, round(times(a, b), 3)] for a, b in zip(AGES, AGES[1:])],
            "wait": [[w, round(1 - times(0, W + w) / times(0, W), 4)] for w in LATE],
            "hours": [round(float(x), 2) for x in hours], "chance": round(chance, 3),
            "apart": {"hours": APART, "stakes": apart(ft, pay, size, allowed)}}
