"""What a pool will pay its voters in the next 47 hours.

Every pool is described by two numbers only: what it has been paying each vote lately, as a multiple of the whole
market, with a short memory (half of the weight on the last 12 hours) and with a long one (4 days). Both are averages
of the fees measured hour by hour, cleaned of the hour and of the weekend (season.py), at the votes of now.

    pay expected / market = exp(b0 + b1 log(short) + b2 log(long) + b3 max(0, log(their mean / 1.5)))

b1 + b2 come out around 0.8 and b3 around -0.8: a pool that pays less than the market climbs back a little, and
above one and a half times the market what is on top almost all goes away within the 47 hours, because the burst of
fees ends and other votes come in. An estimate that takes a peak at face value is wrong exactly on the pools it picks.

A second line of the same kind says how much a vote of now will be diluted by the votes that will come (or gain from
those that will leave): incentives are known in advance, and only that is uncertain about them.

Both are fitted again on every run, on every pool and every third hour of the history (Poisson regressions: what they
estimate is the average outcome, the thing an allocation earns), so no setting has to be chosen by hand.
"""
import numpy as np

from . import SOON, W
from . import season

FAST, SLOW = 12.0, 96.0        # half-lives of the two memories, hours
BEND = 1.5                     # times the market: above it a pool's pay falls back
EPS = 0.005                    # so that a pool with no fees has a logarithm
STEP = 3                       # hours between two training moments
WARMUP = 7 * 24                # hours of history before the first of them
MIN_ROWS = 4000
VOTE_LAGS = (6, 24, 48, 168)   # recent moves of the votes, for the second line
RIDGE = 0.01

# fitted on 9 Nov - 29 Dec 2026: used only when there is not enough history to fit
FALLBACK = {"pay": [0.0, 0.44, 0.39, -0.85], "votes": [0.0, -0.02, -0.30, -0.08, -0.08, 0.08, 0.03]}


# ---------------------------------------------------------------- regression

def fit_poisson(X, y, w, ridge=RIDGE, iters=60):
    """Poisson regression with log link: the weighted mean of exp(Xb) - y Xb, plus a small ridge on the standardized
    slopes. Newton's method, halving a step that does not improve. Returns [intercept, slopes...]."""
    w = w / w.sum()
    mu = (w[:, None] * X).sum(0)
    sd = np.sqrt((w[:, None] * (X - mu) ** 2).sum(0))
    sd[sd < 1e-12] = 1.0
    Z = np.column_stack([np.ones(len(X)), (X - mu) / sd])
    pen = np.full(Z.shape[1], float(ridge))
    pen[0] = 0.0
    b = np.zeros(Z.shape[1])
    b[0] = np.log(max((w * y).sum(), 1e-12))

    def loss(b):
        eta = np.clip(Z @ b, -30, 30)
        return (w * (np.exp(eta) - y * eta)).sum() + 0.5 * (pen * b * b).sum()
    cur = loss(b)
    for _ in range(iters):
        m = np.exp(np.clip(Z @ b, -30, 30))
        g = Z.T @ (w * (m - y)) + pen * b
        H = (Z * (w * m)[:, None]).T @ Z + np.diag(pen + 1e-12)
        d = np.linalg.solve(H, g)
        t = 1.0
        while t > 1e-6:
            new = loss(b - t * d)
            if new <= cur:
                break
            t /= 2
        b, gain = b - t * d, cur - new
        cur = new
        if gain < 1e-10:
            break
    slopes = b[1:] / sd
    return np.concatenate([[b[0] - (slopes * mu).sum()], slopes])


# ---------------------------------------------------------------- features

class Features:
    """The averages of every pool at every hour of a history. `stock`: True for the pools with a tokenized stock."""

    def __init__(self, st, stock, last=None):
        """last: number of complete hours to use (default: all but the hour in progress)."""
        self.st, self.stock = st, np.asarray(stock, dtype=bool)
        self.T = st.n - 1 if last is None else last
        F, V = np.maximum(st.F[:, :self.T], 0.0), st.V[:, :self.T]
        self.F, self.V = F, V
        self.S, self.tables = season.curves(F, self.stock, st.t0, W + 2)
        self.kind = np.where(self.stock, 0, 1)
        self.cumS = np.concatenate([np.zeros((2, 1)), np.cumsum(self.S, 1)], 1)
        life = np.cumsum((V > 0) | (F > 0), 1) > 0             # a pool counts from its first votes or fees
        clean = F / np.maximum(self.S[self.kind, :self.T], 0.2)
        self.avg = {}
        for hl in (FAST, SLOW):
            self.avg[hl] = _decayed(clean, life, hl)

    def ahead(self, c, frac=0.0, hours=W):
        """Weight of the 47 hours (or fewer) that start `frac` of an hour into column c, by kind of pool."""
        at = lambda x: self.cumS[:, int(x)] + (x - int(x)) * self.S[:, min(int(x), self.S.shape[1] - 1)]
        return (at(c + frac + hours) - at(c + frac))[self.kind]

    def averages(self, c, partial=None, frac=0.0):
        """Average clean fees per hour at the start of column c, short and long memory; with `partial` (the fees of
        the hour in progress, `frac` of it gone) at this very moment."""
        out = []
        for hl in (FAST, SLOW):
            num, den = self.avg[hl]
            n, d = num[:, c], den[:, c]
            if partial is not None and frac > 0:
                k = 0.5 ** (frac / hl)
                n = n * k + np.maximum(partial, 0) / np.maximum(self.S[self.kind, c], 0.2)
                d = d * k + frac
            out.append(n / np.maximum(d, 1e-9))
        return out


def _decayed(x, life, hl):
    """Sums of x and of the hours lived, each hour halving in weight every hl hours: column c holds what is known at
    the start of hour c."""
    n, T = x.shape
    num, den = np.zeros((n, T + 1)), np.zeros((n, T + 1))
    k = 0.5 ** (1.0 / hl)
    for t in range(T):
        num[:, t + 1] = num[:, t] * k + x[:, t] * life[:, t]
        den[:, t + 1] = den[:, t] * k + life[:, t]
    return num, den


def pay_terms(fast, slow, votes, share, market):
    """The three terms of the first line, from what the pool would pay a vote in 47 hours at its two rates."""
    part = share / (votes + share)
    x1 = np.log(fast * part / (market * share) + EPS)
    x2 = np.log(slow * part / (market * share) + EPS)
    return np.stack([x1, x2, np.maximum(0.0, (x1 + x2) / 2 - np.log(BEND))], -1)


def vote_terms(fast, inc, votes, past, share, market):
    """The terms of the second line: what the pool pays now, incentives included, and how its votes moved."""
    rel = np.log((fast + inc) * share / (votes + share) / (market * share) + 0.02)
    moves = [np.clip(np.log((votes + share) / (p + share)), -2, 2) for p in past]
    return np.stack([rel, np.maximum(0.0, rel)] + moves, -1)


# ---------------------------------------------------------------- fit and forecast

class Model:
    def __init__(self, pay, votes, info=None):
        self.pay, self.votes, self.info = np.asarray(pay, float), np.asarray(votes, float), info or {}


def training_rows(ft, share, upto):
    """Every third hour whose 47 hours are over by column `upto`: (X, y, w) of the two lines."""
    st, F, V = ft.st, ft.F, ft.V
    part = share / (V + share)
    paid = np.concatenate([np.zeros((len(V), 1)), np.cumsum(F * part, 1)], 1)
    thin = np.concatenate([np.zeros((len(V), 1)), np.cumsum(1 / (V + share), 1)], 1)
    A, B = [], []
    for c in range(upto - W, WARMUP - 1, -STEP):
        votes = V[:, c]
        on = votes > 0
        if on.sum() < 20:
            continue
        fast, slow = ft.averages(c)
        ahead = ft.ahead(c)
        fast, slow = fast * ahead, slow * ahead
        market = fast.sum() / votes.sum()
        if not market > 0:
            continue
        unit = market * share
        X = pay_terms(fast[on], slow[on], votes[on], share, market)
        A.append((X, (paid[on, c + W] - paid[on, c]) / unit, np.full(on.sum(), unit)))
        inc = st.N[on, c]
        Z = vote_terms(fast[on], inc, votes[on], [V[on, max(0, c - h)] for h in VOTE_LAGS], share, market)
        diluted = np.minimum(5.0, (votes[on] + share) * (thin[on, c + W] - thin[on, c]) / W)
        rel = (fast[on] + inc) / (votes[on] + share) / market
        B.append((Z, diluted, np.sqrt(np.minimum(rel, 20)) * (votes[on] > 20000) + 1e-6))
    return [tuple(np.concatenate(x) for x in zip(*rows)) if rows else None for rows in (A, B)]


def fit(ft, share, upto=None):
    """Both lines on everything known by column `upto` (default: now)."""
    a, b = training_rows(ft, share, ft.T if upto is None else upto)
    n = len(a[1]) if a else 0
    if n < MIN_ROWS:
        return Model(FALLBACK["pay"], FALLBACK["votes"], {"rows": n, "fallback": True})
    return Model(fit_poisson(*a), fit_poisson(*b, ridge=0.001), {"rows": n})


def forecast(ft, model, share, c, frac=0.0):
    """For every pool, at `frac` of hour c: what it should pay all its voters in the next 47 hours if the votes stay
    as they are (the dilution to come is already inside), USD. Dict of arrays:
    fees, inc   the two parts of it
    fast, slow  the same 47 hours at the short and the long memory's rate, taken at face value
    dilution    what a vote of now will be worth on average, 1 when no votes move
    soon        the part of the fees due in the first 12 hours, by the clock alone
    market      USD the average vote of the market makes at the present rate"""
    st = ft.st
    votes = st.V[:, c]
    partial = st.F[:, c] if frac > 0 else None
    fast, slow = ft.averages(c, partial, frac)
    ahead = ft.ahead(c, frac)
    fast, slow = fast * ahead, slow * ahead
    market = max(fast.sum() / max(votes.sum(), 1.0), 1e-12)
    X = pay_terms(fast, slow, votes, share, market)
    pay = np.exp(np.clip(model.pay[0] + X @ model.pay[1:], -20, 4)) * market * share
    pay[(fast + slow) <= 0] = 0.0
    inc = st.N[:, c]
    Z = vote_terms(fast, inc, votes, [st.V[:, max(0, c - h)] for h in VOTE_LAGS], share, market)
    dilution = np.clip(np.exp(np.clip(model.votes[0] + Z @ model.votes[1:], -5, 5)), 0.05, 2.0)
    return {"fees": pay * (votes + share) / share, "inc": inc * dilution, "fast": fast, "slow": slow,
            "soon": ft.ahead(c, frac, SOON) / np.maximum(ahead, 1e-9), "scheduled": inc, "dilution": dilution, "votes": votes, "market": market}
