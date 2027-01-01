"""The check of every hour, on the history: python tests/check.py FOLDER    (about ten minutes)

FOLDER holds the files of the data branch (engine.npz, state.json.gz, alloc.json). First, what track.py says that the
forecasts had earned after every hour and up to now, against the plain sum over pools and hours: now is the last run,
and then other minutes of the past, as if the monitor had stopped there. Then what the check of each of the last 12
hours is worth: all the forecasts of the past made again with the two lines as they are and with that check left out,
each day with a model fitted on the days before, and what the two splits really earned in the same 47 hours. What
learn.py adds is left out of both: tests/learn.py looks at that.
"""
import copy
import gzip
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from engine import HOUR, W                                      # noqa: E402
from engine import learn as LN                                  # noqa: E402
from engine import model as M                                   # noqa: E402
from engine import store as ST                                  # noqa: E402
from engine import track as TK                                  # noqa: E402
from engine.run import Names, chain_of                          # noqa: E402


def by_hand(st, t, x, end, now):
    """What the votes x made from t to end. Of the hour in progress the monitor has the fees up to now only."""
    got = 0.0
    for i in np.flatnonzero(x):
        for c in range(st.col(t), st.col(end - 1) + 1):
            a, b = st.ts(c), st.ts(c + 1)
            secs = min(b, end) - max(a, t)
            got += (st.F[i, c] * secs / (min(b, now) - a) + st.I[i, c] * secs / HOUR) * x[i] / (st.V[i, c] + x[i])
    return got


def stopped(st, now):
    """The history as it was at `now`, fees in proportion to the part of its hour that had gone."""
    s, c = copy.copy(st), st.col(now)
    s.F, s.I, s.V = st.F[:, :c + 1].copy(), st.I[:, :c + 1], st.V[:, :c + 1]
    if c < st.n - 1:
        s.F[:, c] *= (now - st.ts(c)) / HOUR
    return s


def main():
    folder = Path(sys.argv[1])
    st = ST.Store.load(folder / "engine.npz")
    with gzip.open(folder / "state.json.gz", "rt") as f:
        names = Names(json.load(f))
    now = json.loads((folder / "alloc.json").read_text())["generated"]
    stock, votable = (np.array([f(k) for k in st.keys]) for f in (names.stock, names.votable))
    rows, at = TK.opened(st), TK.places(st)
    net, size = np.array([chain_of(k) for k in st.keys]), float(rows[-1][2])

    rng, worst, n = np.random.default_rng(1), 0.0, 0
    for stop in [now] + [now - int(rng.integers(1, 30 * HOUR)) for _ in range(5)]:
        s = stopped(st, stop)
        for j in rng.permutation(len(rows))[:40]:
            t, _, votes, _, splits = rows[j]
            if t >= stop:
                continue
            x = TK.votes_of(st, at, votes, splits)[int(rng.integers(len(splits)))]
            got = TK.along(s, t, x[None], stop)[0][0]
            for h in np.flatnonzero(~np.isnan(got)):
                end = min(stop, t + W * HOUR) if h == W else t + (int(h) + 1) * HOUR
                worst, n = max(worst, abs(got[h] - by_hand(s, t, x, end, stop))), n + 1
    print(f"{n} checks of the open forecasts made by hand, largest difference {worst:.1e} $")

    # the first run after the 47 hours settles a forecast, or a later one, within the hour, when one of its pools has not
    # been read since
    settled, votes, splits, keys = [], rows[0][2], rows[0][4], TK.over(st)["keys"]
    pool = keys[splits[4][1][0]]
    for ago, read in ((-60, now), (180, now), (180, now - 600), (HOUR + 60, now - 2 * HOUR)):
        s, t = copy.copy(st), now - ago - W * HOUR
        s.track, s.meta = [], {"open": [[t] + rows[0][1:]], "past": {"keys": keys, "rows": []}}
        settled.append(TK.settle(s, now, read={pool: read}))
        for x, got in zip(TK.votes_of(st, at, votes, splits), s.track[0][4] if s.track else []):
            worst = max(worst, abs(got - round(by_hand(st, t, x, t + W * HOUR, now), 4)))
    print(f"settled a minute early, 3 minutes after, 3 minutes after with a pool not read, an hour after: {settled}")
    assert settled == [0, 1, 0, 1]

    # in an average a forecast counts for the time until the next one
    x, t = rng.random(40), np.sort(rng.integers(0, 40 * HOUR, 40))
    assert np.allclose(TK.quantile(x, np.full(40, 0.1), [0.1, 0.5, 0.9]), np.quantile(x, [0.1, 0.5, 0.9]))
    assert TK.stands([0, 300, 600, 4 * HOUR, 9 * HOUR]).tolist() == [300 / (3 * HOUR), 300 / (3 * HOUR), 1, 1, 1]
    assert np.allclose(TK.stands(t)[:-1].sum(), np.minimum(np.diff(t), 3 * HOUR).sum() / (3 * HOUR))

    rows, LN.learn = {}, lambda *a: {"z": None}
    with_check = M.pay_terms
    for name in ("with", "without"):
        M.pay_terms = with_check if name == "with" else lambda fast, slow, rate, turn: with_check(fast, slow, rate, turn * 0)
        s = copy.copy(st)
        s.track, s.meta = [], {}
        TK.redo(s, stock, net, votable, size, st.meta["live_from"])
        TK.settle(s, now)
        rows[name] = s.track
    M.pay_terms = with_check
    mkt = np.array([r[2] for r in rows["with"]])
    block = np.array([(r[0] - rows["with"][0][0]) // (2 * 24 * HOUR) for r in rows["with"]])
    pick = np.random.default_rng(0).integers(0, block.max() + 1, (4000, block.max() + 1))
    print(f"{len(mkt)} forecasts, {size:,.0f} votes: times the average vote without the check and with it")
    for i, k in enumerate(TK.KS):
        a, b = (np.array([r[4][i] for r in rows[x]]) for x in ("without", "with"))
        A, B = (np.array([x[block == j].sum() for j in range(block.max() + 1)]) for x in (a, b))
        lo, hi = np.quantile(B[pick].sum(1) / A[pick].sum(1) - 1, [0.05, 0.95])
        print(f"{k:2d} pools: {a.sum() / mkt.sum():.2f} and {b.sum() / mkt.sum():.2f} ({b.sum() / a.sum() - 1:+.1%}, 9 in 10 between "
              f"{lo:+.1%} and {hi:+.1%}); under the average vote {np.mean(a < mkt):.0%} and {np.mean(b < mkt):.0%} of the times")
    sys.exit(1 if worst > 2e-4 or W != 47 else 0)


if __name__ == "__main__":
    main()
