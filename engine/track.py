"""Every forecast is kept and checked when its 47 hours are over.

Every three hours the engine writes down the split it would suggest to a position of `size` votes with 1, 2, 3, 5, 8,
10, 15 and 20 pools at most, and what it expects from each. 47 hours later it writes next to them what those votes
would really have earned (the fees and incentives of every hour, shared with the votes that were there) and what the
average vote of the market earned meanwhile. The page shows it as it is, and corrects its estimates by it.

A settled row: [time, live, market, [estimate per KS], [earned per KS], old estimate, old earned, [correction per
KS]]. live is 0 for the forecasts made again on the history before the engine went online, each with a model fitted
only on the days before it. Then the previous radar at the same moment, when the monitor has it, and the correction
the page was applying to the estimates at that time.
"""
import numpy as np

from . import DAY, HOUR, W
from . import allocate as AL

KS = (1, 2, 3, 5, 8, 10, 15, 20)
EVERY = 3 * HOUR
KEEP = 120 * DAY
RECENT = 30 * DAY
PRIOR = 0.92            # earned / estimated: 0.95 on 24 Nov - 29 Dec 2026, and a little less because the settings of
                        # the model were chosen looking at the same days
PRIOR_ROWS = 80         # its weight: ten days of forecasts


def suggest(fc, net, allowed, size):
    pay = fc["fees"] + fc["inc"]
    out = []
    for k in KS:
        share = AL.allocate(pay, fc["votes"], net, size, allowed=allowed, pools=k)
        x = share / 100 * size
        out.append((float(AL.earned(pay, np.maximum(fc["votes"], 1.0), x).sum()), share))
    return out


def weights(st, t):
    """(first column, weight of each of the 48 columns) of the 47 hours after t."""
    c, frac = st.col(t), (int(t) % HOUR) / HOUR
    w = np.ones(W + 1)
    w[0], w[-1] = 1 - frac, frac
    return c, w


def paid(st, t, x):
    """What x votes per pool earned in the 47 hours after t."""
    c, w = weights(st, t)
    i = np.flatnonzero(x > 0)
    got = (st.F[i, c:c + W + 1] + st.I[i, c:c + W + 1]) * w
    others = st.V[i, c:c + W + 1]
    return float((got * x[i, None] / (others + x[i, None])).sum())


def average_vote(st, t):
    """What one vote of the whole market earned in the 47 hours after t."""
    c, w = weights(st, t)
    got = (st.F[:, c:c + W + 1] + st.I[:, c:c + W + 1]).sum(0)
    return float((got * w / np.maximum(st.V[:, c:c + W + 1].sum(0), 1.0)).sum())


def note(st, fc, net, allowed, size, now):
    """Writes down this moment's forecast, when the last one is three hours old."""
    logs = st.meta.setdefault("open", [])
    if logs and now - logs[-1]["t"] < EVERY - 600:
        return False
    rows = []
    for est, share in suggest(fc, net, allowed, size):
        rows.append([round(est, 4), {st.keys[i]: int(share[i]) for i in np.flatnonzero(share)}])
    logs.append({"t": int(now), "size": float(size), "rows": rows, "cal": correction(st, now)})
    pot = np.where(allowed, fc["fees"] + fc["inc"], 0.0)
    st.P[:, st.col(now)] = pot
    return True


def settle(st, now, old=None):
    """The forecasts whose 47 hours are complete. old: [[time, estimate, earned, ...]] of the previous radar."""
    still, done = [], 0
    ready = st.ts(st.col(now))                       # up to here every hour is complete
    for lg in st.meta.get("open") or []:
        t = lg["t"]
        if t + (W + 1) * HOUR > ready:
            still.append(lg)
            continue
        if st.col(t) < 0:
            continue
        real = []
        for _, share in lg["rows"]:
            x = np.zeros(len(st.keys))
            for k, pc in share.items():
                if k in st.idx:
                    x[st.idx[k]] = pc / 100 * lg["size"]
            real.append(round(paid(st, t, x), 4))
        near = min(old or [], key=lambda r: abs(r[0] - t), default=None)
        prev = [round(near[1], 2), round(near[2], 2)] if near and abs(near[0] - t) <= 2400 else [None, None]
        st.track.append([t, int(lg.get("live", 1)), round(average_vote(st, t) * lg["size"], 4), [r[0] for r in lg["rows"]], real]
                        + prev + [lg.get("cal") or [1.0] * len(KS)])
        done += 1
    st.meta["open"] = still
    st.track = sorted((r for r in st.track if r[0] >= now - KEEP), key=lambda r: r[0])
    return done


def correction(st, now, prior=PRIOR):
    """Earned over estimated for each of KS, on the last 30 days, with ten days' worth of the figure found on the
    history: what the estimates shown are multiplied by. The fewer the pools, the more the best ones on paper were
    lucky, so it never goes down with more pools: neighbours in the wrong order share their average."""
    rows = [r for r in st.track if r[0] >= now - RECENT]
    groups = []
    for i in range(len(KS)):
        e, g = sum(r[3][i] for r in rows), sum(r[4][i] for r in rows)
        unit = e / len(rows) if rows else 1.0
        groups.append([min(1.2, max(0.6, (g + prior * PRIOR_ROWS * unit) / (e + PRIOR_ROWS * unit))), 1])
        while len(groups) > 1 and groups[-2][0] > groups[-1][0]:
            (a, n), (b, m) = groups[-2:]
            groups[-2:] = [[(a * n + b * m) / (n + m), n + m]]
    return [round(v, 4) for v, n in groups for _ in range(n)]


def summary(st, now):
    """What the page shows: per number of pools and per day, estimated (as shown then), earned, market. p10, p50 and
    p90 are earned over estimated with today's correction: the range around today's estimate."""
    cal = correction(st, now)
    rows = [r for r in st.track if r[0] >= now - 45 * DAY]
    recent = [r for r in rows if r[0] >= now - RECENT]
    by_k = []
    for i, k in enumerate(KS):
        if not recent:
            break
        raw, was = np.array([r[3][i] for r in recent]), np.array([r[7][i] for r in recent])
        g, m = np.array([r[4][i] for r in recent]), np.array([r[2] for r in recent])
        e, q = raw * was, np.quantile(g / np.maximum(raw * cal[i], 1e-9), [0.1, 0.5, 0.9])
        by_k.append({"k": k, "est": round(e.mean(), 2), "got": round(g.mean(), 2), "mkt": round(m.mean(), 2),
                     "under": round(float((g < m).mean()), 3), "close": round(float((np.abs(g / np.maximum(e, 1e-9) - 1) < 0.25).mean()), 3),
                     "p10": round(q[0], 3), "p50": round(q[1], 3), "p90": round(q[2], 3)})
    days = {}
    for r in rows:
        days.setdefault(r[0] // DAY * DAY, []).append(r)
    per_day = []
    for d, rs in sorted(days.items()):
        per_day.append([d, int(any(r[1] for r in rs)), round(np.mean([r[2] for r in rs]), 1),
                        [round(np.mean([r[3][i] * r[7][i] for r in rs]), 1) for i in range(len(KS))],
                        [round(np.mean([r[4][i] for r in rs]), 1) for i in range(len(KS))]])
    prev = [r for r in recent if r[5] is not None]
    return {"ks": list(KS), "cal": cal, "by_k": by_k, "days": per_day, "n": len(recent),
            "live": sum(1 for r in recent if r[1]), "open": len(st.meta.get("open") or []),
            "from": min((r[0] for r in recent), default=None), "live_from": st.meta.get("live_from"),
            "due": min((lg["t"] + (W + 1) * HOUR for lg in st.meta.get("open") or [] if lg.get("live", 1)), default=None),
            "old": {"n": len(prev), "est": round(np.mean([r[5] for r in prev]), 2),
                    "got": round(np.mean([r[6] for r in prev]), 2),
                    "under": round(float(np.mean([r[6] < r[2] for r in prev])), 3),
                    "close": round(float(np.mean([abs(r[6] / r[5] - 1) < 0.25 for r in prev if r[5] > 0])), 3)}
            if prev else None}


def reliability(st, now, share, days=14):
    """Per pool, on the forecasts of the last days: (earned / estimated, typical miss), NaN with too few of them."""
    last = st.col(now) - W
    cols = [c for c in range(max(0, st.col(now) - days * 24), last + 1) if not np.isnan(st.P[:, c]).all()]
    n = len(st.keys)
    if len(cols) < 8:
        return np.full(n, np.nan), np.full(n, np.nan)
    part = share / (st.V + share)
    got = np.concatenate([np.zeros((n, 1)), np.cumsum((st.F + st.I) * part, 1)], 1)
    e = np.stack([np.nan_to_num(st.P[:, c]) * part[:, c] for c in cols], 1)
    g = np.stack([got[:, c + W] - got[:, c] for c in cols], 1)
    enough = (e > 0.5).sum(1) >= 8
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = np.where(enough, g.sum(1) / e.sum(1), np.nan)
        miss = np.where(e > 0.5, np.abs(np.log(np.maximum(g, 0.05) / np.maximum(e, 1e-9))), 0.0)
        typical = np.where(enough, np.exp(miss.sum(1) / np.maximum((e > 0.5).sum(1), 1)) - 1, np.nan)
    return ratio, typical
