"""What learning from the trials is worth: python tests/learn.py FOLDER (about ten minutes)

FOLDER holds the files of the data branch (engine.npz, state.json.gz, alloc.json). First, that with the levers at zero
the forecast is the one of the two lines, that the splits made many at once earn what allocate.py's do, and that what a
trial says a split earned is the plain sum over pools and hours, with nothing of what comes after the trial's end. Then
the forecasts of the past are made again without learning and with it, one every three hours, each day with what was
known the day before, and compared on what they really earned. In between, the same for when.py: what a split made at
any hour earned in each hour after it, and what the stakes of a wallet earned moving one at a time.
"""
import copy
import gzip
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine import HOUR, W, allocate as AL, learn as LN, model as M, store as ST, track as TK, when as WH  # noqa: E402
from engine.run import Names, chain_of  # noqa: E402


def main():
    folder = Path(sys.argv[1])
    st = ST.Store.load(folder / "engine.npz")
    names = Names(json.load(gzip.open(folder / "state.json.gz", "rt")))
    now = json.loads((folder / "alloc.json").read_text())["generated"]
    stock = np.array([names.stock(k) for k in st.keys])
    votable = np.array([names.votable(k) for k in st.keys])
    net, size = np.array([chain_of(k) for k in st.keys]), float(TK.opened(st)[-1][2])
    share, rng = size / 10, np.random.default_rng(1)
    ft = M.Features(st, stock)
    model = M.fit(ft, share)

    c, frac = st.col(now), (now % HOUR) / HOUR
    plain, zero = M.forecast(ft, model, share, c, frac), M.forecast(ft, model, share, c, frac, tune=[0.0] * len(M.LEVERS))
    m = M.moment(ft, share, c, frac)
    line = np.exp(np.clip(model.pay[0] + m["X"] @ model.pay[1:], -20, 4)) * m["market"] * (m["votes"] + share)
    live = (m["fast"] + m["slow"]) > 0
    # where there are fewer than 10,000 votes never more than twice the pace of the last 48 hours, by hand
    top, ahead = np.full(len(line), np.inf), ft.ahead(c, frac)
    for i in np.flatnonzero(live & (st.V[:, c] < 10_000)):
        made, lived = max(st.F[i, c], 0.0) / max(ft.S[ft.kind[i], c], 0.2), frac
        for h in range(max(0, c - 48), c):
            made, lived = made + max(st.F[i, h], 0.0) / max(ft.S[ft.kind[i], h], 0.2), lived + ft.life[i, h]
        top[i] = 2 * made / max(lived, 1.0) * ahead[i]
    assert np.array_equal(plain["fees"], zero["fees"]) and np.allclose(plain["fees"][live], np.minimum(line, top)[live], rtol=1e-9)
    print(f"expected to pay {plain['fees'].sum():,.0f} $, held back in {(line > top)[live].sum()} pools of {live.sum()}, for "
          f"{np.maximum(line - top, 0)[live].sum():,.0f} $")

    trials = LN.Trials(ft, model, share, size, votable)
    assert trials.at.max() + W <= ft.T and all(LN.starts(st, int(a)) for a in trials.at)
    z, worst, loss = LN.variants()[0], 0.0, []
    for j in rng.integers(0, len(trials.all), 12):
        t = trials.all[j]
        some = z[rng.integers(0, len(z), 6)]
        said = trials.score(some, [j], real=True)[0]
        fees, inc = M.bend(model, t["m"], share, some)
        pay, others = fees + inc, np.maximum(t["m"]["votes"], 1.0)
        for k, K in enumerate(LN.KS):
            i, x = LN.split_many(pay, others, size, K)
            for v in range(len(some)):
                hand = 0.0
                for pool, votes in zip(i[v], x[v]):
                    for h in range(W):
                        hand += t["real"][pool, h] * votes / max(t["held"][pool, h] + votes, 1e-9)
                worst = max(worst, abs(hand / t["average"] - said[v, k]))
                mine = float((pay[v][i[v]] * x[v] / (others[i[v]] + x[v])).sum())
                best = AL.allocate(pay[v], others, np.zeros(len(others)), size, pools=K, least=0.0, net_cost=0.0) / 100 * size
                loss.append(mine / float(AL.earned(pay[v], others, best).sum()))
    print(f"what the trials say, against the sum made by hand: largest difference {worst:.1e}; the splits made many at "
          f"once earn {np.mean(loss):.4f} of allocate.py's, {np.min(loss):.3f} at worst")
    assert worst < 1e-9 and np.mean(loss) > 0.99

    expected = WH.expected(ft, model, share)
    at, made, mean = WH.splits(ft, expected, share, size, votable)
    worst = 0.0
    for a in rng.integers(0, len(at), 12):
        c = st.col(int(at[a]))
        m = M.moment(ft, share, c)
        pay, votes = sum(x[0] for x in M.bend(model, m, share, np.zeros((1, len(M.LEVERS))))), np.maximum(m["votes"], 1.0)
        pools = np.argsort(-pay / (votes + size / 20) * (votable & (m["votes"] > 0)), kind="stable")[:LN.LIVE]
        i, x = LN.split_many(pay[None, pools], votes[pools], size, WH.K)
        average = [(np.maximum(st.F[:, h], 0).sum() + st.I[:, h].sum()) / st.V[:, h].sum() for h in range(c, c + W)]
        hand = np.zeros(W)
        for pool, mine in zip(pools[i[0]], x[0]):
            per = [max(st.F[pool, h], 0) / (st.V[pool, h] + share) for h in range(c, c + W)]
            cut = min(1.0, LN.CAP * sum(average) / max(sum(per), 1e-300))
            for h in range(W):
                hand[h] += (max(st.F[pool, c + h], 0) * cut + st.I[pool, c + h]) * mine / (st.V[pool, c + h] + mine) / size
        worst = max(worst, np.abs(hand / made[a, :W] - 1).max(), abs(sum(average) / mean[a, :W].sum() - 1))
    asked = WH.when(ft, model, share, size, votable)
    print(f"{len(at)} splits, one an hour: each hour after them by hand, largest difference {worst:.1e}; {asked['ages'][0][2]:.2f} times "
          f"the average vote at first, {asked['ages'][-1][2]:.2f} once free; the hour of the clock, by chance {asked['chance']:.0%} of the times")
    assert worst < 1e-9

    # the stakes of a wallet: for each way to divide it a start at random, every hour of its history made by hand
    worst, loss = 0.0, []
    for parts in ((1.0,), *WH.STAKES):
        for later in (0, WH.APART):
            start, sizes = M.WARMUP + int(rng.integers(0, W)), [size * p for p in parts]
            got, X = WH.wallet(st, expected, sizes, later, start, ft.T, votable), np.zeros((len(parts), len(st.keys)))
            for c in range(start, ft.T):
                for k, own in enumerate(sizes):
                    gone = c - start - later * k
                    if c == start or gone >= W and gone % W == 0:
                        X[k] = 0.0
                        rest, votes = X.sum(0), np.maximum(st.V[:, c], 1.0)
                        X[k] = WH.pick(expected[c - M.WARMUP], st.V[:, c], rest, own, votable)
                        assert abs(X[k].sum() / own - 1) < 1e-9 and (X[k] > 0).sum() <= WH.K
                        pay, others = expected[c - M.WARMUP] * votes / (votes + rest) * (st.V[:, c] > 0), votes + rest
                        best = AL.allocate(pay, others, np.zeros(len(pay)), own, votable, WH.K, 0.0, net_cost=0.0) / 100 * own
                        loss.append(AL.earned(pay, others, X[k]).sum() / AL.earned(pay, others, best).sum())
                hand = sum((max(st.F[i, c], 0) + st.I[i, c]) * X[:, i].sum() / (st.V[i, c] + X[:, i].sum()) for i in np.flatnonzero(X.any(0)))
                worst = max(worst, abs(hand / max(got[c - start], 1e-12) - 1))
    print(f"the stakes of a wallet: every hour by hand, largest difference {worst:.1e}; their splits earn {np.mean(loss):.4f} of "
          f"allocate.py's, {np.min(loss):.3f} at worst; percent more than all together, at the same hour and {WH.APART} hours apart: "
          + ", ".join(f"{'/'.join(f'{100 * p:.0f}' for p in parts)} {same:+.1f} {spaced:+.1f}" for parts, same, spaced, _ in asked["apart"]["stakes"]))
    assert worst < 1e-9 and np.mean(loss) > 0.99

    # what comes of the estimates, by the votes of the stake: two sizes by hand, with the splits of allocate.py
    came, said = {n: r for n, r, *_ in TK.sizes(st, now)}, []
    for own, prior in (TK.SIZES[0], TK.SIZES[5]):
        part = []
        for c in range(max(0, st.col(now - TK.RECENT)), st.n - W):
            if np.isnan(st.P[:, c]).all():
                continue
            pay, others, due, paid = np.nan_to_num(st.P[:, c]), np.maximum(st.V[:, c], 1.0), 0.0, 0.0
            x = AL.allocate(pay, others, np.zeros(len(pay)), own, pools=AL.POOLS, least=0.0, net_cost=0.0) / 100 * own
            for i in np.flatnonzero(x):
                mine = pay[i] * x[i] / (others[i] + x[i])
                due += mine
                paid += min(3 * mine, sum((max(st.F[i, h], 0.0) + st.I[i, h]) * x[i] / (st.V[i, h] + x[i]) for h in range(c, c + W)))
            part.append(paid / due)
        cut = len(part) // 4
        said.append((own, came[own], (sum(sorted(part)[cut:-cut]) / (len(part) - 2 * cut) * len(part) + prior * 80) / (len(part) + 80)))
    print("earned over estimated, by the votes of the stake: " + ", ".join(f"{n:,} {a:.3f} ({b:.3f} by hand)" for n, a, b in said))
    assert all(abs(a - b) < 0.02 for _, a, b in said) and list(came.values()) == sorted(came.values())

    rows, learn = {}, LN.learn
    for name in ("with", "without"):
        LN.learn = learn if name == "with" else lambda *a: {"z": None}
        s = copy.copy(st)
        s.track, s.meta = [], {}
        TK.redo(s, stock, net, votable, size, st.meta["live_from"])
        TK.settle(s, now)
        rows[name] = s.track
    LN.learn = learn
    mkt = np.array([r[2] for r in rows["with"]])
    block = np.array([(r[0] - rows["with"][0][0]) // (2 * 24 * HOUR) for r in rows["with"]])
    pick = np.random.default_rng(0).integers(0, block.max() + 1, (4000, block.max() + 1))
    print(f"{len(mkt)} forecasts, {size:,.0f} votes: times the average vote without learning and with it")
    for i, k in enumerate(TK.KS):
        a, b = (np.array([r[4][i] for r in rows[x]]) for x in ("without", "with"))
        A, B = (np.array([x[block == j].sum() for j in range(block.max() + 1)]) for x in (a, b))
        lo, hi = np.quantile(B[pick].sum(1) / A[pick].sum(1) - 1, [0.05, 0.95])
        half = block <= block.max() // 2
        print(f"{k:2d} pools: {a.sum() / mkt.sum():.3f} and {b.sum() / mkt.sum():.3f} ({b.sum() / a.sum() - 1:+.1%}, 9 in 10 between "
              f"{lo:+.1%} and {hi:+.1%}; first half {b[half].sum() / a[half].sum() - 1:+.1%}, second {b[~half].sum() / a[~half].sum() - 1:+.1%})")


if __name__ == "__main__":
    main()
