"""Which limits earn most: python tests/limits.py FOLDER [VOTES] [HOURS]

FOLDER has the files of the `data` branch. The algorithm of now goes again over its history, as track.redo() does: every day
with a model fitted on the days before, and every two days with what the trials over by then would have taught it. One
moment every HOURS (6 if not said), a position of VOTES (350,000) is split by engine/allocate.py with several numbers of
pools and limits per pool, and every split is followed for its 47 hours with the fees, the incentives and the votes there
really were. What it earned is in times the average vote of the same hours, and next to what the page starts from
(allocate.POOLS and MOST, one pool per token): percent more or less, where that falls 9 times in 10 (stretches of two days
drawn at random), and how often the split ended under the average vote. The last 30 days are also on their own. A pool that
paid more than four times the average vote counts as if it had paid four (learn.CAP): one lucky burst, in a pool that one
limit takes and another does not, would decide the whole comparison.

About ten minutes with two processors, one or two more for every week of history.
"""
import gzip
import json
import os
import sys
from datetime import datetime, timezone
from multiprocessing import Pool
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from engine import HOUR, W, allocate as AL, learn as LN, model as M, store as ST, track as TK      # noqa: E402
from engine.run import Names, chain_of      # noqa: E402

POOLS = (3, 5, 8, 10, 15, 20)
LIMITS = (0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 1.0)
BLOCK, DRAWS, LATE = 48, 4000, 30 * 24
NOW = (AL.POOLS, AL.MOST, True)


def load(folder):
    global st, F, kin, net, stock, votable, mean
    st = ST.Store.load(Path(folder) / "engine.npz")
    with gzip.open(Path(folder) / "state.json.gz", "rt") as f:
        names = Names(json.load(f))
    F = np.maximum(st.F, 0.0)
    st.kin = kin = [names.kin(k) for k in st.keys]
    net, stock, votable = (np.array([f(k) for k in st.keys]) for f in (chain_of, names.stock, names.votable))
    mean = (F + st.I).sum(0) / np.maximum(st.V.sum(0), 1.0)


def again(job):
    """[(column, what every way to split earned in its 47 hours, in times the average vote)] of two days from column c0."""
    c0, step, size, ways = job
    out, tune = [], None
    for day in (c0, c0 + 24):
        if day + W > st.n - 1:
            break
        ft = M.Features(st, stock, last=day, upto=min(day + 24, st.n - 1))
        model = M.fit(ft, size / 10)
        if tune is None:
            tune = LN.learn(ft, model, size / 10, size, votable)["z"]
        for c in range(day, min(day + 24, st.n - W), step):
            fc, hours = M.forecast(ft, model, size / 10, c, tune=tune), slice(c, c + W)
            pay, got, average = fc["fees"] + fc["inc"], [], mean[hours].sum()
            paid = (F[:, hours] / (st.V[:, hours] + size / 10)).sum(1) / average
            made = F[:, hours] * np.minimum(1.0, LN.CAP / np.maximum(paid, 1e-9))[:, None] + st.I[:, hours]
            for pools, most, apart in ways:
                share = AL.allocate(pay * fc["pull"], fc["votes"], net, size, allowed=votable & (pay > 0), pools=pools,
                                    most=most, kin=kin if apart else None)
                i = np.flatnonzero(share)
                x = (share[i] / 100 * size)[:, None]
                got.append(float((made[i] * x / (st.V[i, hours] + x)).sum() / (average * size)))
            out.append((c, got))
    return out


def against(at, a, b):
    """Percent that b earned more than a, and the 5th and the 95th percentile of the same with the stretches of two days
    drawn at random."""
    block = (at - at[0]) // BLOCK
    A, B = (np.bincount(block, x) for x in (a, b))
    pick = np.random.default_rng(0).integers(0, len(A), (DRAWS, len(A)))
    return [100 * (v - 1) for v in (B.sum() / A.sum(), *np.quantile(B[pick].sum(1) / np.maximum(A[pick].sum(1), 1e-9), [0.05, 0.95]))]


def main():
    folder, size = sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 350_000.0
    step = int(sys.argv[3]) if len(sys.argv) > 3 else 6
    load(folder)
    ways = [(k, m, True) for k in POOLS for m in LIMITS if k * m >= 1] + [(AL.POOLS, AL.MOST, False)]
    first = next(c for c in range(TK.FIRST // HOUR, st.n) if st.ts(c) % (24 * HOUR) == 0)
    with Pool(os.cpu_count(), load, (folder,)) as pool:
        # the days at the end have more trials to learn from: one job at a time, the longest first
        jobs = [(c0, step, size, ways) for c0 in range(first, st.n - W, 48)][::-1]
        made = sorted(x for rows in pool.imap_unordered(again, jobs) for x in rows)
    at, made = np.array([c for c, _ in made]), dict(zip(ways, np.array([got for _, got in made]).T))
    late = at >= at[-1] - LATE
    day = lambda c: datetime.fromtimestamp(st.ts(int(c)), timezone.utc).strftime("%d/%m/%Y")
    print(f"{size:,.0f} votes, {len(at)} splits made from {day(at[0])} to {day(at[-1])}, {late.sum()} of them in the last 30 days")
    print(f"against {NOW[0]} pools, {NOW[1]:.0%} at most in each, one per token: what the page starts from\n")
    print("pools limit | times   | more than now, 9 in 10   | under the average | worst | last 30 days: times, more than now, 9 in 10, under")
    for way in ways:
        x, now = made[way], made[NOW]
        d, e = against(at, now, x), against(at[late], now[late], x[late])
        print(f"{way[0]:5d} {way[1]:5.0%} | {x.mean():.3f}x | {d[0]:+5.1f}% ({d[1]:+5.1f} {d[2]:+5.1f}) | {(x < 1).mean():17.1%} | {x.min():5.2f} "
              f"| {x[late].mean():.3f}x {e[0]:+5.1f}% ({e[1]:+5.1f} {e[2]:+5.1f}) {(x[late] < 1).mean():5.1%}"
              + ("   <- now" if way == NOW else "" if way[2] else "   more pools per token"))


if __name__ == "__main__":
    main()
