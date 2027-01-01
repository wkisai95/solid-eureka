"""What a pool will pay its voters in the next 47 hours.

Every pool is described by what it has been paying each vote lately, as a multiple of the whole market, with a short
memory (half of the weight on the last 12 hours) and with a long one (4 days). Both are averages of the fees measured
hour by hour, cleaned of the hour and of the weekend (season.py), at the votes of now.

    level = log(mean of the two), peak = max(0, level - log 1.5)
    pay expected / market = exp(b0 + b1 log(short) + b2 log(long) + b3 peak
                                + (b4 + b5 peak) late + (b6 + b7 max(0, level)) missed)

b1 + b2 come out around 0.8 and b3 around -0.9: a pool that pays less than the market climbs back a little, and above
one and a half times the market what is on top almost all goes away within the 47 hours, because the burst of fees ends
and other votes come in. An estimate that takes a peak at face value is wrong exactly on the pools it picks.

The second row is the check of every hour. Each of the last 12 hours is put next to what the short memory expected when
it began, given what happened to all the pools together. missed is how far short of half of them the pool did better: a
pool that is above the market for one lucky hour is not one that pays well (b7 about -1). late is how much better or
worse the last hour went: at a peak it tells whether the peak is still on (b5 about 0.2). See README, «Il controllo di
ogni ora».

A second line of the same kind says how much a vote of now will be diluted by the votes that will come (or gain from
those that will leave): incentives are known in advance, and only that is uncertain about them.

A pool that few vote (FEW) is never expected to pay more than twice what it has been paying over the last 48 hours, at the
same hours of the week (RECENT, TOP): the long memory keeps for days a burst that is over, and the floor under the
logarithm turns nothing into a few cents. Next to the votes of a large position that is nothing; for a small one, in a
pool without votes, it looked like the best pool of all, and it paid nothing.

Both are fitted again on every run, on every pool and every third hour of the history (Poisson regressions: what they
estimate is the average outcome, the thing an allocation earns), so no setting has to be chosen by hand.

A regression looks at all the pools alike, while a split lives of the few it picks. So learn.py watches what the splits
earned in the trials and bends the two lines accordingly: LEVERS are the things it may turn, bend() turns them. The bent
lines choose the pools and share out the votes; the dollars expected are still those of the lines as fitted, because what
makes a good choice is not what makes a good estimate (bent, they promise 12% too much, and as they are 1%).
"""
import numpy as np

from . import W
from . import season

FAST, SLOW = 12.0, 96.0        # half-lives of the two memories, hours
HOURS = 12                     # the last ones, checked one by one
LATE = 0.5                     # half-life, in hours, of `late`: three quarters of it are the last hour
BEND = 1.5                     # times the market: above it a pool's pay falls back
EPS = 0.005                    # so that a pool with no fees has a logarithm
RECENT, TOP, FEW = 48, 2.0, 1e4     # hours, how many times what it paid in them a pool may be expected to pay, when it has fewer votes than this
QUIET = 0.1                    # times the market: under it an hour with no fees is no news
STEP = 3                       # hours between two training moments
WARMUP = 7 * 24                # hours of history before the first of them
MIN_ROWS = 4000
VOTE_LAGS = (6, 24, 48, 168)   # recent moves of the votes, for the second line
RIDGE = 0.01
LIVES = (FAST, SLOW, 6.0, 24.0, 168.0)     # the two memories and the ones the levers compare them with
VERSION = 5                    # changes with the model: the forecasts of the past are made again (track.redo)

# What learn.py may turn, and how far its variants go (one standard deviation). All at zero: the two lines as fitted.
LEVERS = (
    ("short", 0.12),           # weight moved from the long memory to the short one
    ("contrast", 0.25),        # how far apart good and bad pools are held to be
    ("peak", 0.35),            # the brake on the peaks (b3)
    ("late", 0.5),             # the last hour (b4, b5)
    ("missed", 0.5),           # the hours missed out of 12 (b6, b7)
    ("dilution", 0.5),         # the votes expected to come or to go
    ("incentives", 0.15),      # next to the fees
    ("big", 0.04),             # pools with many votes
    ("stock", 0.15),           # pools with a tokenized stock
    ("h6", 0.1),               # the last 6 hours next to the short memory
    ("d7", 0.1),               # the last 7 days next to the long one
    ("h24", 0.1),              # the last 24 hours next to the long one
    ("inflow", 0.15),          # votes that came in the last 24 hours
    ("base", 0.15),            # pools on Base
    ("young", 0.15),           # pools born in the last 14 days
    ("fresh_peak", 0.15),      # peaks of the last hours, not of the last days
    ("last3", 0.15),           # how the last 3 hours or so went next to what was expected of them
    ("uneven", 0.15),          # hours very different from each other
    ("stock_peak", 0.15),      # tokenized stocks that pay more than the market
)
SPREAD = np.array([s for _, s in LEVERS])
MANY, YOUNG = 4e5, 14 * 24     # votes, hours
THREE = 0.5 ** (np.arange(HOURS) / 2.0)
THREE = THREE / THREE.sum()    # weights of the last 12 hours in `last3`, half of them on the last two

# fitted on 9 Nov - 29 Dec 2026: used only when there is not enough history to fit
FALLBACK = {"pay": [0.0, 0.44, 0.40, -0.86, 0.04, 0.17, 0.02, -1.0], "votes": [0.0, -0.02, -0.30, -0.08, -0.08, 0.08, 0.03]}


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

    def __init__(self, st, stock, last=None, upto=None):
        """last: number of complete hours to learn from (default: all but the hour in progress); upto: where the
        averages stop, when the forecasts to make are later than that."""
        self.st, self.stock = st, np.asarray(stock, dtype=bool)
        self.T = st.n - 1 if last is None else last
        end = max(self.T, upto or 0)
        F, V = np.maximum(st.F[:, :end], 0.0), st.V[:, :end]
        self.F, self.V = F, V
        self.S, self.tables = season.curves(F[:, :self.T], self.stock, st.t0, end - self.T + W + 2)
        self.kind = np.where(self.stock, 0, 1)
        self.cumS = np.concatenate([np.zeros((2, 1)), np.cumsum(self.S, 1)], 1)
        life = np.cumsum((V > 0) | (F > 0), 1) > 0             # a pool counts from its first votes or fees
        self.life, self.clean = life, F / np.maximum(self.S[self.kind, :end], 0.2)
        self.avg = {hl: _decayed(self.clean, life, hl) for hl in LIVES}
        none = np.zeros((len(F), 1))
        self.sums = [np.concatenate([none, np.cumsum(x, 1)], 1) for x in (self.clean, life)]
        self.born = np.where(life.any(1), np.argmax(life, 1), end) if end else np.zeros(len(F), dtype=int)
        self.base = np.array([str(k).split(":")[0] == "8453" for k in st.keys], dtype=float)

    def gone(self, c, frac=0.0, hours=np.arange(W + 1)):
        """Weight of the first 0, 1, ... 47 hours (or `hours`) after `frac` of an hour into column c, for the two kinds
        of pool."""
        x = c + frac + hours
        i = x.astype(int)
        at = self.cumS[:, i] + (x - i) * self.S[:, np.minimum(i, self.S.shape[1] - 1)]
        return at - at[:, :1]

    def ahead(self, c, frac=0.0):
        """Weight of the 47 hours that start `frac` of an hour into column c, by pool."""
        return self.gone(c, frac)[self.kind, -1]

    def averages(self, c, partial=None, frac=0.0, lives=(FAST, SLOW)):
        """Average clean fees per hour at the start of column c, short and long memory; with `partial` (the fees of
        the hour in progress, `frac` of it gone) at this very moment."""
        out = []
        for hl in lives:
            num, den = self.avg[hl]
            n, d = num[:, c], den[:, c]
            if partial is not None and frac > 0:
                k = 0.5 ** (frac / hl)
                n = n * k + np.maximum(partial, 0) / np.maximum(self.S[self.kind, c], 0.2)
                d = d * k + frac
            out.append(n / np.maximum(d, 1e-9))
        return out

    def lately(self, c, partial=None, frac=0.0):
        """Average clean fees per hour of the last RECENT hours, all alike, at the start of column c; with `partial` at
        this very moment."""
        n, d = (x[:, c] - x[:, max(0, c - RECENT)] for x in self.sums)
        if partial is not None and frac > 0:
            n, d = n + np.maximum(partial, 0) / np.maximum(self.S[self.kind, c], 0.2), d + frac
        return n / np.maximum(d, 1.0)

    def hours(self, c, partial=None, frac=0.0):
        """Each of the last 12 hours, the newest first, counted back from `frac` of an hour into column c: the clean
        fees made in it, and what the short memory was when it began. Two arrays [pool, hour]."""
        back = np.arange(c - 1, c - 1 - HOURS, -1)
        made, (num, den) = self.clean[:, back], self.avg[FAST]
        n, d = num[:, back], den[:, back]
        if partial is not None and frac > 0:            # an hour then straddles two columns
            newer = np.column_stack([np.maximum(partial, 0) / np.maximum(self.S[self.kind, c], 0.2), frac * made[:, :-1]])
            k = 0.5 ** (frac / FAST)
            n, d = n * k + frac * made * self.life[:, back], d * k + frac * self.life[:, back]
            made = newer + (1 - frac) * made
        return made, n / np.maximum(d, 1e-9)

    def due(self, c, seen=None, frac=0.0):
        """For the page: the last 12 complete hours, the newest first. USD of fees expected in each, given how all the
        pools together went [pool, hour], and in how many of them the pool made more [pool]. Then what was expected of
        the hour in progress in the part of it already gone, `frac` [pool]."""
        back = np.arange(c - 1, c - 1 - HOURS, -1)
        made, usual = self.F[:, back], self.hours(c)[1] * np.maximum(self.S[self.kind][:, back], 0.2)
        seen = np.ones(len(made), dtype=bool) if seen is None else seen
        usual = usual * np.exp(tides(made[seen], usual[seen]))
        so_far, present = np.maximum(self.st.F[:, c], 0.0), self.averages(c)[0] * np.maximum(self.S[self.kind, c], 0.2) * frac
        return usual, (made > usual).sum(1), present * np.exp(tides(so_far[seen], present[seen]))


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


def turns(made, due, rate, seen=None):
    """How each of the last 12 hours went next to what was expected of it, beyond what happened to all the pools
    together, as a logarithm: [pool, hour]. rate turns fees into times the market. seen: False for the pools whose last
    hours are not all known, that count as steady."""
    seen = np.ones(len(made), dtype=bool) if seen is None else seen
    tide = tides(made[seen], due[seen])
    return (np.log((made * rate[:, None] + QUIET) / (due * rate[:, None] + QUIET)) - tide) * seen[:, None]


def tides(made, due):
    """How much all the pools together made in each hour next to what was expected of them, as a logarithm."""
    a, b = made.sum(0), due.sum(0)
    return np.clip(np.log(np.maximum(a, 1e-9) / np.maximum(b, 1e-9)), -2, 2) * ((a > 0) & (b > 0))


def pay_terms(fast, slow, rate, turn):
    """The terms of the first line. rate: from what a pool would pay in 47 hours to what it pays a vote, in times the
    market."""
    x1, x2 = np.log(fast * rate + EPS), np.log(slow * rate + EPS)
    peak = np.maximum(0.0, (x1 + x2) / 2 - np.log(BEND))
    late = turn @ (0.5 ** (np.arange(HOURS) / LATE) * (1 - 0.5 ** (1 / LATE)))
    missed = np.maximum(0.0, 0.5 - (turn >= 0).mean(1))
    return np.column_stack([x1, x2, peak, late, peak * late, missed, np.maximum(0.0, (x1 + x2) / 2) * missed])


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
        ahead = ft.ahead(c)
        fast, slow = (x * ahead for x in ft.averages(c))
        market = fast.sum() / votes.sum()
        if not market > 0:
            continue
        unit = market * share
        made, due = (x * ahead[:, None] for x in ft.hours(c))
        rate = 1 / (votes + share) / market
        X = pay_terms(fast[on], slow[on], rate[on], turns(made, due, rate)[on])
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


def moment(ft, share, c, frac=0.0, fresh=None):
    """What the two lines look at, and what the levers add, for every pool at `frac` of hour c. fresh: False for the
    pools whose last hour has not been read yet: they are not checked on it."""
    st = ft.st
    votes, inc = st.V[:, c], st.N[:, c]
    partial = st.F[:, c] if frac > 0 else None
    ahead = ft.ahead(c, frac)
    fast, slow, h6, h24, d7 = (x * ahead for x in ft.averages(c, partial, frac, LIVES))
    market = max(fast.sum() / max(votes.sum(), 1.0), 1e-12)
    made, due = (x * ahead[:, None] for x in ft.hours(c, partial, frac))
    rate = 1 / (votes + share) / market
    turn = turns(made, due, rate, fresh)
    X = pay_terms(fast, slow, rate, turn)
    Z = vote_terms(fast, inc, votes, [st.V[:, max(0, c - h)] for h in VOTE_LAGS], share, market)
    log6, log24, log7 = (np.log(x * rate + EPS) for x in (h6, h24, d7))
    stock = ft.stock.astype(float)
    E = np.column_stack([np.log((votes + share) / MANY), stock, log6 - X[:, 0], log7 - X[:, 1], log24 - X[:, 1], Z[:, 3],
                         ft.base, c - ft.born < YOUNG, X[:, 2] * (X[:, 0] - X[:, 1]), turn @ THREE, turn.std(1),
                         stock * np.maximum(0.0, (X[:, 0] + X[:, 1]) / 2)])
    return {"X": X, "Z": Z, "E": E, "votes": votes, "inc": inc, "fast": fast, "slow": slow, "market": market,
            "top": np.where(votes < FEW, TOP * ft.lately(c, partial, frac) * ahead, np.inf)}


def bend(model, m, share, z):
    """What every pool should pay, fees and incentives apart, at a moment(), with the levers at z (in spreads): one row
    per row of z."""
    f = np.atleast_2d(np.asarray(z, float)) * SPREAD
    q = np.repeat(model.pay[None, 1:], len(f), 0)
    q[:, 0] += f[:, 0]
    q[:, 1] -= f[:, 0]
    q[:, 2] *= np.exp(f[:, 2])
    q[:, 3:5] *= np.exp(f[:, 3:4])
    q[:, 5:7] *= np.exp(f[:, 4:5])
    pay = np.exp(np.clip(np.exp(f[:, 1:2]) * (model.pay[0] + q @ m["X"].T) + f[:, 7:] @ m["E"].T, -20, 4))
    fees = np.minimum(pay * m["market"] * (m["votes"] + share), m["top"])
    fees[:, (m["fast"] + m["slow"]) <= 0] = 0.0
    return fees, m["inc"] * thinned(model, m) ** (1 + f[:, 5:6]) * np.exp(f[:, 6:7])


def thinned(model, m):
    """What a vote of now will be worth on average in the next 47 hours: the second line."""
    return np.clip(np.exp(np.clip(model.votes[0] + m["Z"] @ model.votes[1:], -5, 5)), 0.05, 2.0)


def forecast(ft, model, share, c, frac=0.0, fresh=None, tune=None):
    """For every pool, at `frac` of hour c: what it should pay all its voters in the next 47 hours if the votes stay
    as they are (the dilution to come is already inside), USD. fresh: see moment(). tune: the levers as learn.py left
    them. Dict of arrays:
    fees, inc   the two parts of it
    pull        how much more, or less, the pool counts when the votes are shared out, for what the trials taught: 1 on
                average, a dollar expected each
    fast, slow  the same 47 hours at the short and the long memory's rate, taken at face value
    dilution    what a vote of now will be worth on average, 1 when no votes move
    kind        0 for the pools with a tokenized stock, 1 for the others: the clock they follow
    lift        what the check of the last 12 hours alone does to the fees forecast (1: nothing)
    market      USD the average vote of the market makes at the present rate"""
    m = moment(ft, share, c, frac, fresh)
    rows = np.zeros((2, len(LEVERS)))
    if tune is not None:
        rows[1] = tune
    (fees, bent), (inc, also) = bend(model, m, share, rows)
    pay, bent = fees + inc, bent + also
    pull = np.where(pay > 0, bent / np.where(pay > 0, pay, 1.0), 1.0) * (pay.sum() / max(bent.sum(), 1e-12) if pay.any() else 1.0)
    return {"fees": fees, "inc": inc, "pull": pull, "fast": m["fast"], "slow": m["slow"], "scheduled": m["inc"],
            "dilution": thinned(model, m), "votes": m["votes"], "market": m["market"], "kind": ft.kind,
            "lift": np.exp(np.clip(m["X"][:, 3:] @ model.pay[4:], -3, 3))}
