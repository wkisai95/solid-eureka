"""The check of every hour, on the history: python tests/check.py FOLDER    (about ten minutes)

FOLDER holds the files of the data branch (engine.npz, state.json.gz, alloc.json). First, what track.py says that every
forecast had earned hour by hour, against the plain sum over pools and hours. Then what the check of each of the last 12
hours is worth: all the forecasts of the past made again with the model as it is and with that check left out, each day
with a model fitted on the days before, and what the two splits really earned in the same 47 hours.
"""
import copy
import gzip
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from engine import HOUR, W                                      # noqa: E402
from engine import model as M                                   # noqa: E402
from engine import store as ST                                  # noqa: E402
from engine import track as TK                                  # noqa: E402
from engine.run import Names, chain_of                          # noqa: E402


def by_hand(st, t, x, hours):
    got = 0.0
    for i in np.flatnonzero(x):
        for c in range(st.col(t), st.col(t + hours * HOUR - 1) + 1):
            part = (min(st.ts(c + 1), t + hours * HOUR) - max(st.ts(c), t)) / HOUR
            got += (st.F[i, c] + st.I[i, c]) * part * x[i] / (st.V[i, c] + x[i])
    return got


def main():
    folder = Path(sys.argv[1])
    st = ST.Store.load(folder / "engine.npz")
    with gzip.open(folder / "state.json.gz", "rt") as f:
        names = Names(json.load(f))
    now = json.loads((folder / "alloc.json").read_text())["generated"]
    stock, votable = (np.array([f(k) for k in st.keys]) for f in (names.stock, names.votable))
    net, size = np.array([chain_of(k) for k in st.keys]), float(st.meta["open"][-1]["size"])

    rng, worst, n = np.random.default_rng(1), 0.0, 0
    for lg in st.meta["open"]:
        r = lg["rows"][int(rng.integers(len(lg["rows"])))]
        x = TK.votes_of(st, r[1], lg["size"])
        got, _ = TK.along(st, lg["t"], x[None], st.col(now))
        for h in np.flatnonzero(~np.isnan(got[0])) + 1:
            worst, n = max(worst, abs(got[0, h - 1] - by_hand(st, lg["t"], x, int(h)))), n + 1
    print(f"{n} hours of the open forecasts checked by hand, largest difference {worst:.1e} $")

    rows = {}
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
    sys.exit(1 if worst > 1e-6 or W != 47 else 0)


if __name__ == "__main__":
    main()
