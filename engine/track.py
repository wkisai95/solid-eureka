"""Every forecast is kept and checked, every time the monitor brings new data, until its 47 hours are over.

Every three hours the engine writes down the split it would suggest to a position of `size` votes with 1, 2, 3, 5, 8,
10, 15 and 20 pools at most, and what it expects from each. From then on every run, one about every five minutes, checks
it: what those votes have really earned up to that minute (the fees and incentives of every hour, shared with the votes
that were there), next to the part of the estimate due by then and to what the average vote of the market earned
meanwhile. The first run after the 47 hours settles the forecast. The page shows it all as it is, and corrects its
estimates by the settled ones; what the last hours say of the next forecast is in the model instead (model.py).

A settled row: [time, live, market, [estimate per KS], [earned per KS], old estimate, old earned, [correction per
KS]]. live is 0 for the forecasts made again on the history before the engine went online, each with a model fitted
only on the days before it (redo). Then the previous radar at the same moment, when the monitor has it, and the
correction the page was applying to the estimates at that time.

meta["open"]: the forecasts with hours to go, {"t", "live", "size", "cal", "rows": [[estimate, {pool: percent},
parts] per KS]}. parts is where the estimate comes from: the fees of pools with a tokenized stock, the fees of the
others (each kind has its clock) and the incentives. meta["past"]: the same for the ones settled in the last 45 days,
to check them at any hour, with the pools as numbers of a list: {"keys": [pool], "rows": [[time, live, size,
correction, [[estimate, [pool, percent, pool, percent, ...], parts] per KS]]]}.
"""
import copy

import numpy as np

from . import DAY, HOUR, SOON, W
from . import allocate as AL
from . import model as M

KS = (1, 2, 3, 5, 8, 10, 15, 20)
EVERY = 3 * HOUR
KEEP = 120 * DAY
RECENT = 30 * DAY
SHOWN = 45 * DAY        # the forecasts the page counts by day, and the splits kept
FIRST = 17 * DAY        # history before the first forecast made again
PRIOR = 0.92            # earned / estimated: 0.95 on 24 Nov - 29 Dec 2026, and a little less because the settings of
                        # the model were chosen looking at the same days
PRIOR_ROWS = 80         # its weight: ten days of forecasts


def suggest(fc, net, allowed, size):
    """[(estimate, percent per pool, parts)] for each of KS."""
    pay, others = fc["fees"] + fc["inc"], np.maximum(fc["votes"], 1.0)
    out = []
    for k in KS:
        share = AL.allocate(pay, fc["votes"], net, size, allowed=allowed, pools=k)
        made = AL.earned(pay, others, share / 100 * size)
        fees = made * fc["fees"] / np.maximum(pay, 1e-12)
        out.append((float(made.sum()), share, [float(fees[fc["kind"] == 0].sum()), float(fees[fc["kind"] == 1].sum()),
                                               float((made - fees).sum())]))
    return out


def hourly(st, now, c, to):
    """What every pool made in the hours from c up to `to`, fees and incentives, USD. The hour in progress counts as if
    it went on like this to its end: its fees are only the ones up to now, its incentives already those of all of it."""
    made, j, gone = st.F[:, c:to] + st.I[:, c:to], st.col(now) - c, (int(now) % HOUR) / HOUR
    if gone and 0 <= j < to - c:
        made[:, j] += st.F[:, c + j] * (1 / gone - 1)
    return made


def along(st, t, X, now):
    """What each split had earned one hour after t, two hours after, ... 47 hours after, and in the last column up to
    now (or to the end, when it is over); the same for an average vote. [split, 48] and [48], NaN for the hours still
    to come. X: votes, [split, pool]."""
    t, end = int(t), min(int(now), int(t) + W * HOUR)
    got, vote = np.full((len(X), W + 1), np.nan), np.full(W + 1, np.nan)
    c, start = st.col(t), (t % HOUR) / HOUR
    if c < 0 or end <= t:
        return got, vote
    have, last, part = (end - t) // HOUR, st.col(end), (end % HOUR) / HOUR
    to = last + (1 if part else 0)
    made, votes, i = hourly(st, now, c, to), st.V[:, c:to], np.flatnonzero(X.any(0))
    x = X[:, i, None]
    # the moments to check: whole hours after t, that end `start` of an hour into a column, then the last one
    j, into = np.append(np.arange(1, have + 1), last - c), np.append(np.full(have, start), part)
    at = np.append(np.arange(have), W)

    def add(h):
        h = np.concatenate([h, np.zeros(h.shape[:-1] + (1,))], -1)
        return np.cumsum(h, -1)[..., j] - (1 - into) * h[..., j] - start * h[..., :1]
    got[:, at] = add((made[i] * x / np.maximum(votes[i] + x, 1e-9)).sum(1))
    vote[at] = add(made.sum(0) / np.maximum(votes.sum(0), 1.0))
    return got, vote


def votes_of(st, share, size):
    x = np.zeros(len(st.keys))
    for k, pc in share.items():
        if k in st.idx:
            x[st.idx[k]] = pc / 100 * size
    return x


def follow(st, ft, now):
    """Every forecast of the last 45 days, checked at every hour and now. Arrays: t, live, age [forecast]; est, the part
    of the estimate due by then, and got [forecast, KS, 48]; mkt, the average vote [forecast, 48]. The first 47 columns
    are the hours after t, NaN when still to come; the last one is `age` hours after it, the moment of this run, or the
    end of the 47 hours when they are over."""
    past = st.meta.get("past") or {"keys": [], "rows": []}
    at = np.array([st.idx.get(k, -1) for k in past["keys"]] + [-1], dtype=int)
    rows = []
    for t, live, size, cal, splits in past["rows"]:
        X = np.zeros((len(KS), len(st.keys)))
        for x, (_, pairs, _) in zip(X, splits):
            i, pc = at[np.array(pairs[::2], dtype=int)], np.array(pairs[1::2], dtype=float)
            x[i[i >= 0]] = pc[i >= 0] / 100 * size
        rows.append((t, live, size, cal, X, [(r[0], r[2]) for r in splits]))
    for lg in st.meta.get("open") or []:
        rows.append((lg["t"], int(lg.get("live", 1)), lg["size"], lg.get("cal") or [1.0] * len(KS),
                     np.stack([votes_of(st, r[1], lg["size"]) for r in lg["rows"]]), [(r[0], _parts(r)) for r in lg["rows"]]))
    rows = sorted((r for r in rows if now - SHOWN <= r[0] and st.col(r[0]) >= 0), key=lambda r: r[0])
    n = len(rows)
    out = {"t": np.array([r[0] for r in rows], dtype=np.int64), "live": np.array([r[1] for r in rows], dtype=int),
           "est": np.zeros((n, len(KS), W + 1)), "got": np.zeros((n, len(KS), W + 1)), "mkt": np.zeros((n, W + 1))}
    out["age"] = np.minimum(now - out["t"], W * HOUR) / HOUR
    for j, (t, live, size, cal, X, ests) in enumerate(rows):
        out["got"][j], vote = along(st, t, X, now)
        out["mkt"][j] = vote * size
        hours = np.append(np.arange(1, W + 1), out["age"][j])
        gone = ft.gone(st.col(t), (t % HOUR) / HOUR, np.append(0, hours))
        clock = np.stack([gone[0, 1:] / gone[0, W], gone[1, 1:] / gone[1, W], hours / W])
        out["est"][j] = np.array([p for _, p in ests]) @ clock * np.array(cal)[:, None]
    out["est"] *= pace(out)
    return out


def pace(ck):
    """How much sooner than the clock says the money comes, [forecast, KS, 48]: a split is chosen while its pools are
    at their best, and earns more in the first hours than in the last ones. Learned for each forecast from the ones of
    the 30 days before that were over by then; 1 with none, and at the last hour."""
    out, t = np.ones(ck["est"].shape), ck["t"]
    over = np.flatnonzero(~np.isnan(ck["mkt"][:, W - 1]))
    if not len(over):
        return out
    share = lambda x: np.concatenate([np.zeros((1, len(KS), W)), np.cumsum(x[over][:, :, :W] / np.maximum(x[over][:, :, W - 1:W], 1e-9), 0)])
    got, est = share(ck["got"]), share(ck["est"])
    hi, lo = np.searchsorted(t[over] + W * HOUR, t, side="right"), np.searchsorted(t[over], t - RECENT)
    for j, (a, b) in enumerate(zip(lo, hi)):
        if b > a:
            out[j, :, :W] += (b - a) / (b - a + 8) * ((got[b] - got[a]) / np.maximum(est[b] - est[a], 1e-9) - 1)
    # now, between one hour and the next
    age = np.maximum(ck["age"], 1.0)
    h, j = age.astype(int), np.arange(len(t))
    a, b = out[j, :, h - 1], out[j, :, np.minimum(h, W - 1)]
    out[:, :, W] = a + (age - h)[:, None] * (b - a)
    return out


def _parts(row):
    """Of an open forecast; one written by an older version has only the total, or a number."""
    return row[2] if len(row) > 2 and isinstance(row[2], list) else [0.0, row[0], 0.0]


def _keep(st, lg):
    """Moves a settled forecast to meta["past"]."""
    past = st.meta.setdefault("past", {"keys": [], "rows": []})
    number = {k: i for i, k in enumerate(past["keys"])}
    splits = []
    for r in lg["rows"]:
        pairs = []
        for k, pc in r[1].items():
            if k not in number:
                number[k] = len(past["keys"])
                past["keys"].append(k)
            pairs += [number[k], int(pc)]
        splits.append([r[0], pairs, [round(x, 2) for x in _parts(r)]])
    past["rows"].append([lg["t"], int(lg.get("live", 1)), lg["size"], lg.get("cal") or [1.0] * len(KS), splits])


def note(st, fc, net, allowed, size, now, live=1, prior=None):
    """Writes down this moment's forecast, when the last one is three hours old."""
    logs = st.meta.setdefault("open", [])
    if logs and now - logs[-1]["t"] < EVERY - 150:          # a run every five minutes: the nearest to three hours
        return False
    rows = []
    for est, share, parts in suggest(fc, net, allowed, size):
        rows.append([round(est, 4), {st.keys[i]: int(share[i]) for i in np.flatnonzero(share)}, [round(p, 2) for p in parts]])
    logs.append({"t": int(now), "live": live, "size": float(size), "rows": rows,
                 "cal": correction(st, now, PRIOR if prior is None else prior)})
    pot = np.where(allowed, fc["fees"] + fc["inc"], 0.0)
    st.P[:, st.col(now)] = pot
    return True


def settle(st, now, old=None, read=None):
    """The forecasts whose 47 hours are over. old: [[time, estimate, earned, ...]] of the previous radar. read: {pool:
    when the monitor last read its fees}: a forecast waits for the pools of its splits to be read after its end, an hour
    at most."""
    still, done = [], 0
    past = st.meta.setdefault("past", {"keys": [], "rows": []})
    for lg in st.meta.get("open") or []:
        t, end = lg["t"], lg["t"] + W * HOUR
        unread = any((read or {}).get(k, end) < end for r in lg["rows"] for k in r[1])
        if now < end + (HOUR if unread else 0):
            still.append(lg)
            continue
        if st.col(t) < 0:
            continue
        got, vote = along(st, t, np.stack([votes_of(st, r[1], lg["size"]) for r in lg["rows"]]), now)
        near = min(old or [], key=lambda r: abs(r[0] - t), default=None)
        prev = [round(near[1], 2), round(near[2], 2)] if near and abs(near[0] - t) <= 2400 else [None, None]
        st.track.append([t, int(lg.get("live", 1)), round(float(vote[-1] * lg["size"]), 4), [r[0] for r in lg["rows"]],
                         [round(float(x), 4) for x in got[:, -1]]] + prev + [lg.get("cal") or [1.0] * len(KS)])
        _keep(st, lg)
        done += 1
    st.meta["open"] = still
    st.track = sorted((r for r in st.track if r[0] >= now - KEEP), key=lambda r: r[0])
    past["rows"] = [r for r in past["rows"] if r[0] >= now - SHOWN]
    return done


def redo(st, stock, net, votable, size, online):
    """Makes again, with the model of today, the forecasts of the days before the engine went online: one every three
    hours, each day with a model fitted on the days before. The ones made live stay as they were. Returns how many."""
    old = {r[0]: r[5:7] for r in st.track}
    new = copy.copy(st)
    new.track, new.P, new.meta = [], st.P.copy(), {}
    first = next((c for c in range(FIRST // HOUR, st.n) if st.ts(c) % DAY == 0), st.n)
    count = 0
    for c0 in range(first, st.n, DAY // HOUR):
        if st.ts(c0) >= online:
            break
        ft = M.Features(st, stock, last=c0, upto=min(c0 + 24, st.n - 1))
        model = M.fit(ft, size / 10)
        for c in range(c0, min(c0 + 24, st.n), EVERY // HOUR):
            if st.ts(c) >= online:
                break
            fc = M.forecast(ft, model, size / 10, c)
            settle(new, st.ts(c))
            count += note(new, fc, net, votable & (fc["fees"] + fc["inc"] > 0), size, st.ts(c), live=0, prior=1.0)
    for r in new.track:
        r[5:7] = old.get(r[0], [None, None])
    st.track = sorted(new.track + [r for r in st.track if r[1]], key=lambda r: r[0])
    st.meta["open"] = new.meta.get("open", []) + [lg for lg in st.meta.get("open") or [] if lg.get("live", 1)]
    st.meta["past"], st.P = new.meta.get("past", {"keys": [], "rows": []}), new.P
    st.meta.pop("soon", None)
    return count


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


def summary(st, ft, now):
    """What the page shows: per number of pools and per day, estimated (as shown then), earned, market. p10, p50 and
    p90 are earned over estimated with today's correction: the range around today's estimate."""
    cal, checked = correction(st, now), follow(st, ft, now)
    rows = [r for r in st.track if r[0] >= now - SHOWN]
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
    prev = [r for r in recent if r[5] is not None]
    return {"ks": list(KS), "cal": cal, "by_k": by_k, "days": per_day(rows), "n": len(recent),
            "soon": soon(checked, now), "hours": by_hour(checked, now), "now": running(checked),
            "live": sum(1 for r in recent if r[1]), "open": len(st.meta.get("open") or []),
            "from": min((r[0] for r in recent), default=None), "live_from": st.meta.get("live_from"),
            "due": min((lg["t"] + W * HOUR for lg in st.meta.get("open") or [] if lg.get("live", 1)), default=None),
            "old": {"n": len(prev), "est": round(np.mean([r[5] for r in prev]), 2),
                    "got": round(np.mean([r[6] for r in prev]), 2),
                    "under": round(float(np.mean([r[6] < r[2] for r in prev])), 3),
                    "close": round(float(np.mean([abs(r[6] / r[5] - 1) < 0.25 for r in prev if r[5] > 0])), 3)}
            if prev else None}


def per_day(rows):
    """[day, any live one, average vote, [estimated per KS], [earned per KS]], the averages of the day's forecasts."""
    days = {}
    for r in rows:
        days.setdefault(r[0] // DAY * DAY, []).append(r)
    return [[d, int(any(r[1] for r in rs)), round(np.mean([r[2] for r in rs]), 1),
             [round(np.mean([r[3][i] * r[7][i] for r in rs]), 1) for i in range(len(KS))],
             [round(np.mean([r[4][i] for r in rs]), 1) for i in range(len(KS))]] for d, rs in sorted(days.items())]


def soon(ck, now):
    """The checks after 12 hours, as summary() does with the settled forecasts. then: of the splits that were under the
    average vote after 12 hours, how many and how many ended under it too; the same for the ones that were not."""
    h = SOON - 1
    ok = ~np.isnan(ck["mkt"][:, h])
    est, got, mkt, t, live = ck["est"][ok, :, h], ck["got"][ok, :, h], ck["mkt"][ok, h], ck["t"][ok], ck["live"][ok]
    new, waiting = t >= now - RECENT, ck["t"][~ok & (ck["live"] > 0)]
    by_k = [{"k": k, "est": round(e, 2), "got": round(g, 2), "mkt": round(mkt[new].mean(), 2), "under": round(u, 3)}
            for k, e, g, u in zip(KS, est[new].mean(0), got[new].mean(0), (got[new] < mkt[new, None]).mean(0))] if new.any() else []
    under = (ck["got"] < ck["mkt"][:, None])[~np.isnan(ck["mkt"][:, W - 1])]
    for i, r in enumerate(by_k):
        a, b = under[:, i, h], under[:, i, W - 1]
        r["then"] = [int(a.sum()), int((a & b).sum()), int((~a).sum()), int((~a & b).sum())]
    ones = [1.0] * len(KS)
    return {"hours": SOON, "by_k": by_k, "n": int(new.sum()), "live": int(live[new].sum()),
            "days": per_day([[int(a), int(b), m, e, g, None, None, ones] for a, b, m, e, g in zip(t, live, mkt, est, got)]),
            "due": int(waiting.min()) + SOON * HOUR if len(waiting) else None}


def by_hour(ck, now):
    """The finished forecasts of the last 30 days at every hour, on average: est, got [KS][hour], mkt [hour]."""
    new = ~np.isnan(ck["mkt"][:, W - 1]) & (ck["t"] >= now - RECENT)
    if not new.any():
        return None
    return {"n": int(new.sum()), **{k: ck[k][new][..., :W].mean(0).round(1).tolist() for k in ("est", "got", "mkt")}}


def running(ck):
    """The live forecasts with hours to go, as they stand now, the newest first: [time, hours gone, [part of the
    estimate due so far per KS], [earned so far per KS], average vote so far]."""
    on = (ck["live"] > 0) & (ck["age"] > 0) & (ck["age"] < W)
    return [[int(ck["t"][j]), round(float(ck["age"][j]), 1), ck["est"][j, :, W].round(2).tolist(),
             ck["got"][j, :, W].round(2).tolist(), round(float(ck["mkt"][j, W]), 2)] for j in np.flatnonzero(on)[::-1]]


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
