"""How the algorithm improves itself on the results of its trials.

The two lines of model.py are fitted on what every pool paid. But a split lives of the few pools it picks, and there
the lines can be a little off in ways that all the other pools hide. So here the judge is the money: 1,000 variants of
the algorithm, each with the levers of model.py moved at random, make again every trial that is over (one every three
hours of the history: a split of 3, 8 and 20 pools, then its 47 hours with the fees, the incentives and the votes there
really were). The variants that would have earned more count more, exponentially, and the levers go to their weighted
average.

How far they go depends on how much the trials say. HEAT is the difference a variant needs, in percent of what the
algorithm earns as it is, added up over the periods of two days, to count e times as much: with few trials the average
stays next to zero, which is the algorithm as fitted, and it moves away from it as trials pile up. Nothing has to be
switched on or reset: every three hours a trial more is over and the whole count is made again, with the lines of now.

proof() is the check on all this. Every two days of the past the levers are set with the trials that were over by then,
and tried on the ones of the two days after. If learning like this would not have earned more than never learning, the
levers stay at zero until it does.

A pool that paid more than CAP times the average vote counts as if it had paid CAP: one lucky burst teaches nothing.
"""
import numpy as np

from . import HOUR, W
from . import allocate as AL
from . import model as M

KS = (3, 8, 20)             # pools of the splits each variant makes: a single one is mostly luck
STEP = 3                    # hours between two trials
SEEDS = (11, 5)             # two draws of variants: the levers are the average of what each says, less left to chance
DRAW = 500                  # variants in each
HEAT = 25.0
BLOCK = 48                  # hours: the trials of two days are nearly the same market, and count as one
CAP = 4.0
FEW = 25                    # at least so many variants have to count: with fewer the average is chance
ENOUGH = 4 * 24 // STEP     # trials before anything is learned
LIVE = 120                  # pools looked at in a trial: the ones some variant could vote
VERSION = 2                 # changes with what is learned and how: the lessons kept are made again (run.lessons)


def variants():
    """The levers of every variant, in spreads: [draw, variant, lever]. The first of each draw is the algorithm as
    fitted."""
    out = np.stack([np.random.default_rng(s).standard_normal((DRAW, len(M.LEVERS))) for s in SEEDS])
    out[:, 0] = 0.0
    return out


def split_many(P, o, size, K, most=AL.MOST, steps=18, near=None):
    """The splits of many variants at once: (indexes [variant, K], votes [variant, K]). P: what each variant expects of
    each pool; o: the votes of the others. At a price for a vote, each pool takes votes until the last one earns that
    much, up to `most` of the position, and the K that make most above that price are kept; the price is the one that
    uses all the votes. near: a price to start from. allocate.py does the same for one split, to the last percent."""
    n, m = P.shape
    k, rows = min(K, m), np.arange(n)[:, None]
    if K == 1:
        return np.argmax(P / (o + size), 1)[:, None], np.full((n, 1), float(size))
    top, q = size * max(most, 1.0 / K), np.sqrt(P * o)

    def at(price):
        x = np.clip(q / np.sqrt(price)[:, None] - o, 0, top)
        i = np.argpartition(price[:, None] * x - P * x / (o + x), k - 1, 1)[:, :k] if k < m else np.repeat(np.arange(m)[None], n, 0)
        return i, x[rows, i]
    if near is None:
        # nobody buys at the highest price; at the lowest, far under what the last vote earns in the K-th pool that has
        # taken all it can, everybody does (a pool with a handful of votes puts the first a thousand times higher)
        hi = (P / o).max(1) + 1e-300
        lo = np.minimum(hi * 1e-4, 0.02 * -np.partition(-P * o / (o + top) ** 2, k - 1, 1)[:, k - 1] + 1e-300)
    else:
        lo, hi, steps = np.full(n, near / 6), np.full(n, near * 6), 11
    for _ in range(steps):
        price = np.sqrt(lo * hi)
        enough = at(price)[1].sum(1) >= size
        lo, hi = np.where(enough, price, lo), np.where(enough, hi, price)
    # just above the price and just under it the pools kept may not be the same: the split that promises more
    best = None
    for price in (hi, lo):
        i, y = at(price)
        y = y * (size / np.maximum(y.sum(1), 1e-9))[:, None]
        value = (P[rows, i] * y / (o[i] + y)).sum(1)
        if best is None:
            best, much = (i, y), value
        else:
            more = (value > much)[:, None]
            best = np.where(more, i, best[0]), np.where(more, y, best[1])
    return best


def price_of(p, o, size, K):
    """What the last vote of the split of one variant earns."""
    i, x = split_many(p[None], o, size, K)
    i, x = i[0][x[0] > 0], x[0][x[0] > 0]
    return float(np.median(p[i] * o[i] / (o[i] + x) ** 2))


def starts(st, c):
    """Whether a trial starts at hour c: one every three hours of the clock."""
    return st.ts(c) // HOUR % STEP == 0


class Trials:
    """The trials of a history, one every three hours, all over by the features' last complete hour."""

    def __init__(self, ft, model, share, size, allowed=None):
        self.model, self.share, self.size = model, share, size
        st, self.all = ft.st, []
        F = np.maximum(st.F, 0.0)
        for c in range(M.WARMUP, ft.T - W + 1):
            if not starts(st, c) or (st.V[:, c] > 0).sum() < 20:
                continue
            m = M.moment(ft, share, c)
            fees, inc = M.bend(model, m, share, np.zeros((1, len(M.LEVERS))))
            worth = (fees[0] + inc[0]) / (m["votes"] + size / 20) * ((m["votes"] > 0) & (True if allowed is None else allowed))
            i = np.argsort(-worth, kind="stable")
            i = AL.apart(i[worth[i] > 0], st.kin)[:LIVE]
            hours = slice(c, c + W)
            average = ((F[:, hours] + st.I[:, hours]).sum(0) / np.maximum(st.V[:, hours].sum(0), 1.0)).sum()
            if len(i) < max(KS) or not average > 0:
                continue
            paid = (F[i, hours] / (st.V[i, hours] + share)).sum(1) / average
            few = {k: (v[i] if k in ("X", "Z", "E", "votes", "inc", "fast", "slow", "top") else v) for k, v in m.items()}
            self.all.append({"c": c, "m": few, "average": average * size, "held": st.V[i, hours],
                             "real": F[i, hours] + st.I[i, hours],
                             "made": F[i, hours] * np.minimum(1.0, CAP / np.maximum(paid, 1e-9))[:, None] + st.I[i, hours]})
        self.at = np.array([t["c"] for t in self.all], dtype=int)

    def score(self, z, which=None, real=False):
        """What the splits of the variants z earned, in times the average vote: [trial, variant, KS]. real: bursts
        included."""
        which = range(len(self.all)) if which is None else which
        out = np.zeros((len(which), len(z), len(KS)))
        for j, t in enumerate(which):
            t = self.all[t]
            fees, inc = M.bend(self.model, t["m"], self.share, z)
            others = np.maximum(t["m"]["votes"], 1.0)
            pay = fees + inc
            for k, K in enumerate(KS):
                near = price_of(pay[0], others, self.size, K) if K > 1 and len(z) > 20 else None
                i, x = split_many(pay, others, self.size, K, near=near)
                x = x[..., None]
                out[j, :, k] = (t["real" if real else "made"][i] * x / np.maximum(t["held"][i] + x, 1e-9)).sum((1, 2)) / t["average"]
        return out


def counts(at, scores, upto=None):
    """How much each variant counts, from the trials over by column `upto`; None when they are too few."""
    on = np.ones(len(at), dtype=bool) if upto is None else at + W <= upto
    if on.sum() < ENOUGH:
        return None
    at, s = at[on], scores[on]
    s = 100 * (s / s[:, 0].mean(0)).mean(2)                         # percent of what the algorithm as fitted earns
    block, better = (at[-1] - at) // BLOCK, 0.0
    for b in np.unique(block):
        of = s[block == b].mean(0)
        better = better + (of - of[0]) * min(1.0, (block == b).sum() * STEP / BLOCK)
    heat = HEAT
    while True:
        w = np.exp((better - better.max()) / heat)
        w /= w.sum()
        if 1 / (w ** 2).sum() >= FEW:
            return w
        heat *= 1.15


def levers(at, scores, z, upto=None):
    """Where the trials over by `upto` say the levers should be, in spreads."""
    out = []
    for s, v in zip(scores, z):
        w = counts(at, s, upto)
        if w is None:
            return np.zeros(z.shape[2])
        out.append(w @ v - v.mean(0))
    return np.mean(out, 0)


def proof(trials, scores, z):
    """Every two days of the past: the levers as the trials over by then would have put them, tried on the ones of the
    two days after. ([trial], [trial, 2, KS] what was earned without and with them, the same with the bursts)."""
    at, when, made, real = trials.at, [], [], []
    for start in range(int(at[0]) + W + BLOCK, int(at[-1]) + 1, BLOCK):
        which = np.flatnonzero((at >= start) & (at < start + BLOCK))
        move = levers(at, scores, z, start)
        if len(which) and move.any():
            both = np.stack([np.zeros(len(move)), move])
            when.append(at[which])
            made.append(trials.score(both, which))
            real.append(trials.score(both, which, real=True))
    if not when:
        return None
    return np.concatenate(when), np.concatenate(made), np.concatenate(real)


def learn(ft, model, share, size, allowed=None):
    """The levers, and the story of how they got there: z (in spreads, all zero when learning does not pay), the
    trials and the variants behind them, and for each of KS what the proof earned, in times the average vote, without
    learning and with it, over all of it and over its last half."""
    trials = Trials(ft, model, share, size, allowed)
    nothing = {"z": [0.0] * len(M.LEVERS), "n": len(trials.all), "variants": len(SEEDS) * DRAW, "on": False, "proof": None}
    if len(trials.all) < ENOUGH:
        return nothing
    z = variants()
    scores = [trials.score(v) for v in z]
    move, seen = levers(trials.at, scores, z), proof(trials, scores, z)
    if seen is None or not np.isfinite(move).all():
        return nothing
    when, made, real = seen
    pays = float((made[:, 1].mean(0) / made[:, 0].mean(0)).mean()) > 1
    late = when >= (when[0] + when[-1]) // 2
    story = {"n": len(when), "from": ft.st.ts(int(when[0])), "ks": list(KS),
             "without": real[:, 0].mean(0).round(4).tolist(), "with": real[:, 1].mean(0).round(4).tolist(),
             "late": [real[late, 0].mean(0).round(4).tolist(), real[late, 1].mean(0).round(4).tolist()]}
    return {**nothing, "z": [round(float(x), 4) for x in move] if pays else nothing["z"], "on": bool(pays), "proof": story}
