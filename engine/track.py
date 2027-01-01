"""Every run writes down a forecast, and checks all of them until their 47 hours are over.

A run, one about every five minutes, writes down the split it would suggest at that moment to a position of `size`
votes with 1, 2, 3, 5, 8, 10, 15 and 20 pools at most, and what it expects from each. From then on every run checks it:
what those votes have really earned up to that minute (the fees and incentives of every hour, shared with the votes
that were there), next to the part of the estimate due by then and to what the average vote of the market earned
meanwhile. The first run after the 47 hours settles the forecast. The page shows it all as it is, and corrects its
estimates by the settled ones; what the last hours say of the next forecast is in the model instead (model.py).

In every average a forecast counts for the time until the next one, three hours at most (stands): the ones made again
on the past, and the live ones of the first day, are three hours apart.

A settled row: [time, live, market, [estimate per KS], [earned per KS], old estimate, old earned, [correction per
KS]]. live is 0 for the forecasts made again on the history before the engine went online, each with a model fitted
only on the days before it (redo). Then the previous radar at the same moment, when the monitor has it, and the
correction the page was applying to the estimates at that time.

Next to what the splits earned goes the place that they would have had among the positions of at least 100,000 votes,
by what a vote made over the same hours (stays.Crowd).

meta["open"]: the forecasts with hours to go, [time, live, size, [correction per KS], [[estimate, [pool, percent, pool,
percent, ...], parts] per KS]]. parts is where the estimate comes from: the fees of pools with a tokenized stock, the
fees of the others (each kind has its clock) and the incentives. The pools are numbers of the list meta["past"]["keys"].
meta["past"]["rows"]: the same, for the ones settled in the last 45 days, to check them at any hour.
"""
import copy

import numpy as np

from . import DAY, HOUR, SOON, W
from . import allocate as AL
from . import learn as LN
from . import model as M

KS = (1, 2, 3, 5, 8, 10, 15, 20)
EVERY = 3 * HOUR        # between two forecasts made again on the past, and between two columns of the store's P
KEEP = 120 * DAY        # after SHOWN one every three hours is kept
RECENT = 30 * DAY
SHOWN = 45 * DAY        # the forecasts the page counts by day, and the splits kept
FIRST = 17 * DAY        # history before the first forecast made again
PRIOR = 0.97            # earned / estimated: 1.00 on 24 Nov - 28 Dec 2026, and a little less because the settings of
                        # the model were chosen looking at the same days
PRIOR_ROWS = 80         # its weight: ten days of forecasts
SIZES = ((100, 0.36), (300, 0.38), (1000, 0.40), (3000, 0.46), (10_000, 0.53), (30_000, 0.66), (100_000, 0.78),
         (300_000, 0.85))       # votes of a stake, and earned / estimated on 24 Nov 2026 - 1 Jan 2027 (sizes)
LUCK = 3.0              # a pool that pays more than this times its estimate counts as if it had paid this


def suggest(fc, net, allowed, size, kin=None):
    """[(estimate, percent per pool, parts)] for each of KS. What the trials taught (`pull`) is in the choice, not in
    the estimate."""
    pay, others = fc["fees"] + fc["inc"], np.maximum(fc["votes"], 1.0)
    out = []
    for k in KS:
        share = AL.allocate(pay * fc["pull"], fc["votes"], net, size, allowed=allowed, pools=k, kin=kin)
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


def stands(t):
    """How much each of these forecasts counts in an average, their times in order: the time until the next one (for
    the last, since the one before), three hours at most; 1 is three hours."""
    if len(t) < 2:
        return np.ones(len(t))
    gap = np.diff(np.asarray(t, dtype=float))
    return np.clip(np.append(gap, gap[-1]), 1.0, EVERY) / EVERY


def over(st):
    """The settled forecasts, and the list of the pools that these and the open ones point to."""
    return st.meta.setdefault("past", {"keys": [], "rows": []})


def numbers(st, share):
    """{pool: percent} as [pool, percent, pool, percent, ...], the pools as numbers of the list."""
    keys = over(st)["keys"]
    number, out = {k: i for i, k in enumerate(keys)}, []
    for k, pc in share.items():
        if k not in number:
            number[k] = len(keys)
            keys.append(k)
        out += [number[k], int(pc)]
    return out


def opened(st):
    """The forecasts with hours to go. The ones written until 30 Dec 2026 had another form."""
    rows = st.meta.setdefault("open", [])
    for j, r in enumerate(rows):
        if isinstance(r, dict):
            rows[j] = [r["t"], int(r.get("live", 1)), r["size"], r.get("cal") or [1.0] * len(KS),
                       [[x[0], numbers(st, x[1]), x[2] if len(x) > 2 and isinstance(x[2], list) else [0.0, x[0], 0.0]] for x in r["rows"]]]
    return rows


def places(st):
    """Row of the store of each pool of the list, -1 when it has left it."""
    return np.array([st.idx.get(k, -1) for k in over(st)["keys"]] + [-1], dtype=int)


def votes_of(st, at, size, splits):
    """The votes of the splits of a forecast, [split, pool]. at: places()."""
    X = np.zeros((len(splits), len(st.keys)))
    for x, (_, pairs, _) in zip(X, splits):
        i, pc = at[np.array(pairs[::2], dtype=int)], np.array(pairs[1::2], dtype=float)
        x[i[i >= 0]] = pc[i >= 0] / 100 * size
    return X


def follow(st, ft, now, crowd=None):
    """Every forecast of the last 45 days, checked at every hour and now. Arrays: t, live, age [forecast]; est, the part
    of the estimate due by then, and got [forecast, KS, 48]; mkt, the average vote [forecast, 48]. The first 47 columns
    are the hours after t, NaN when still to come; the last one is `age` hours after it, the moment of this run, or the
    end of the 47 hours when they are over. at: the place among the big positions after 12 hours, after 47 and now
    [forecast, KS, 3], of: how many they were [forecast, 3], NaN when not known."""
    rows = sorted((r for r in over(st)["rows"] + opened(st) if now - SHOWN <= r[0] and st.col(r[0]) >= 0), key=lambda r: r[0])
    at, n = places(st), len(rows)
    out = {"t": np.array([r[0] for r in rows], dtype=np.int64), "live": np.array([r[1] for r in rows], dtype=int),
           "est": np.zeros((n, len(KS), W + 1)), "got": np.zeros((n, len(KS), W + 1)), "mkt": np.zeros((n, W + 1)),
           "size": np.array([r[2] for r in rows], dtype=float), "at": np.full((n, len(KS), 3), np.nan), "of": np.full((n, 3), np.nan)}
    out["age"] = np.minimum(now - out["t"], W * HOUR) / HOUR
    for j, (t, live, size, cal, splits) in enumerate(rows):
        out["got"][j], vote = along(st, t, votes_of(st, at, size, splits), now)
        out["mkt"][j] = vote * size
        for w, (h, x) in enumerate(((SOON, SOON - 1), (W, W - 1), (out["age"][j], W))):
            if crowd and h > 0 and not np.isnan(vote[x]):
                place, many = crowd.places(t, t + int(h * HOUR), out["got"][j][:, x] / size)
                if many:
                    out["at"][j, :, w], out["of"][j, w] = place, many
        hours = np.append(np.arange(1, W + 1), out["age"][j])
        gone = ft.gone(st.col(t), (t % HOUR) / HOUR, np.append(0, hours))
        clock = np.stack([gone[0, 1:] / gone[0, W], gone[1, 1:] / gone[1, W], hours / W])
        out["est"][j] = np.array([parts for _, _, parts in splits]) @ clock * np.array(cal)[:, None]
    out["est"] *= pace(out)
    return out


def pace(ck):
    """How much sooner than the clock says the money comes, [forecast, KS, 48]: a split is chosen while its pools are
    at their best, and earns more in the first hours than in the last ones. Learned for each forecast from the ones of
    the 30 days before that were over by then; 1 with none, and at the last hour."""
    out, t = np.ones(ck["est"].shape), ck["t"]
    ended = np.flatnonzero(~np.isnan(ck["mkt"][:, W - 1]))
    if not len(ended):
        return out
    w = stands(t[ended])
    share = lambda x: np.concatenate([np.zeros((1, len(KS), W)), np.cumsum(w[:, None, None] * x[ended][:, :, :W] / np.maximum(x[ended][:, :, W - 1:W], 1e-9), 0)])
    got, est, seen = share(ck["got"]), share(ck["est"]), np.append(0.0, np.cumsum(w))
    hi, lo = np.searchsorted(t[ended] + W * HOUR, t, side="right"), np.searchsorted(t[ended], t - RECENT)
    for j, (a, b) in enumerate(zip(lo, hi)):
        if b > a:
            n = seen[b] - seen[a]
            out[j, :, :W] += n / (n + 8) * ((got[b] - got[a]) / np.maximum(est[b] - est[a], 1e-9) - 1)
    # now, between one hour and the next
    age = np.maximum(ck["age"], 1.0)
    h, j = age.astype(int), np.arange(len(t))
    a, b = out[j, :, h - 1], out[j, :, np.minimum(h, W - 1)]
    out[:, :, W] = a + (age - h)[:, None] * (b - a)
    return out


def note(st, fc, net, allowed, size, now, live=1, prior=None):
    """Writes down this moment's forecast; not twice, when a run is made again on the same data."""
    logs, c = opened(st), st.col(now)
    if logs and now <= logs[-1][0]:
        return False
    splits = []
    for est, share, parts in suggest(fc, net, allowed, size, st.kin):
        splits.append([round(est, 4), numbers(st, {st.keys[i]: share[i] for i in np.flatnonzero(share)}), [round(p, 2) for p in parts]])
    logs.append([int(now), live, float(size), correction(st, now, PRIOR if prior is None else prior), splits])
    if not live or np.isnan(st.P[:, max(0, c + 1 - EVERY // HOUR):c + 1]).all():
        st.P[:, c] = np.where(allowed, fc["fees"] + fc["inc"], 0.0)
    return True


def settle(st, now, old=None, read=None):
    """The forecasts whose 47 hours are over. old: [[time, estimate, earned, ...]] of the previous radar. read: {pool:
    when the monitor last read its fees}: a forecast waits for the pools of its splits to be read after its end, an hour
    at most."""
    still, done = [], 0
    rows, past, at = opened(st), over(st), places(st)
    keys = past["keys"]
    for r in rows:
        t, live, size, cal, splits = r
        end = t + W * HOUR
        if now < end or now < end + HOUR and any((read or {}).get(keys[j], end) < end for x in splits for j in x[1][::2]):
            still.append(r)
            continue
        if st.col(t) < 0:
            continue
        got, vote = along(st, t, votes_of(st, at, size, splits), now)
        near = min(old or [], key=lambda o: abs(o[0] - t), default=None)
        prev = [round(near[1], 2), round(near[2], 2)] if near and abs(near[0] - t) <= 2400 else [None, None]
        st.track.append([t, live, round(float(vote[-1] * size), 4), [x[0] for x in splits],
                         [round(float(x), 4) for x in got[:, -1]]] + prev + [cal])
        past["rows"].append(r)
        done += 1
    st.meta["open"], kept = still, []
    for r in sorted(st.track, key=lambda r: r[0]):
        if r[0] >= now - SHOWN or r[0] >= now - KEEP and (not kept or r[0] - kept[-1][0] >= EVERY - 600):
            kept.append(r)
    st.track, past["rows"] = kept, [r for r in past["rows"] if r[0] >= now - SHOWN]
    return done


def redo(st, stock, net, votable, size, online):
    """Makes again, with the model of today, the forecasts of the days before the engine went online: one every three
    hours, each day with a model fitted on the days before, and every two days with what the trials over by then would
    have taught it. The ones made live stay as they were. Returns how many."""
    old, live, past = {r[0]: r[5:7] for r in st.track}, [r for r in opened(st) if r[1]], over(st)
    new = copy.copy(st)
    new.track, new.P = [], st.P.copy()
    new.meta = {"past": {"keys": past["keys"], "rows": [r for r in past["rows"] if r[1]]}}
    first = next((c for c in range(FIRST // HOUR, st.n) if st.ts(c) % DAY == 0), st.n)
    count, tune = 0, None
    for c0 in range(first, st.n, DAY // HOUR):
        if st.ts(c0) >= online:
            break
        ft = M.Features(st, stock, last=c0, upto=min(c0 + 24, st.n - 1))
        model = M.fit(ft, size / 10)
        if (c0 - first) % 48 == 0:
            tune = LN.learn(ft, model, size / 10, size, votable)["z"]
        for c in range(c0, min(c0 + 24, st.n), EVERY // HOUR):
            if st.ts(c) >= online:
                break
            fc = M.forecast(ft, model, size / 10, c, tune=tune)
            settle(new, st.ts(c))
            count += note(new, fc, net, votable & (fc["fees"] + fc["inc"] > 0), size, st.ts(c), live=0, prior=1.0)
    for r in new.track:
        r[5:7] = old.get(r[0], [None, None])
    st.track = sorted(new.track + [r for r in st.track if r[1]], key=lambda r: r[0])
    st.meta["open"], st.meta["past"], st.P = opened(new) + live, over(new), new.P
    return count


def correction(st, now, prior=PRIOR):
    """Earned over estimated for each of KS, on the last 30 days, with ten days' worth of the figure found on the
    history: what the estimates shown are multiplied by. The fewer the pools, the more the best ones on paper were
    lucky, so it never goes down with more pools: neighbours in the wrong order share their average."""
    rows = [r for r in st.track if r[0] >= now - RECENT]
    w = stands([r[0] for r in rows])
    E, G = ((w @ np.array([r[j] for r in rows], dtype=float)).tolist() if rows else [0.0] * len(KS) for j in (3, 4))
    groups = []
    for e, g in zip(E, G):
        unit = e / float(w.sum()) if rows else 1.0
        groups.append([min(1.2, max(0.6, (g + prior * PRIOR_ROWS * unit) / (e + PRIOR_ROWS * unit))), 1])
        while len(groups) > 1 and groups[-2][0] > groups[-1][0]:
            (a, n), (b, m) = groups[-2:]
            groups[-2:] = [[(a * n + b * m) / (n + m), n + m]]
    return [round(v, 4) for v, n in groups for _ in range(n)]


def sizes(st, now, pools=AL.POOLS):
    """What comes of the estimate of a split, by the votes of the stake: [[votes, earned over estimated, the tenth and the
    ninetieth percentile of earned over the estimate so corrected], ...], from the forecasts of the last 30 days as they
    were (st.P), with ten days' worth of the figure found on the history. The average is of the middle half of them: a
    payment read once in days, and spread over all their hours, is enough to spoil the others.

    A large stake can only go where many vote, and there the estimates are right. A small one goes where few do: those
    pools pay by fits and starts, and among hundreds of them the split picks the ones that the forecast overrates. So
    the smaller the stake, the less comes of what it was promised; it never goes up as the stake gets smaller."""
    R, out = np.maximum(st.F, 0.0) + st.I, []
    past = [c for c in range(max(0, st.col(now - RECENT)), st.n - W) if not np.isnan(st.P[:, c]).all()]
    for size, prior in SIZES:
        came = []
        for c in past:
            pay, others = np.nan_to_num(st.P[:, c]), np.maximum(st.V[:, c], 1.0)
            i = np.argsort(-pay / (others + size / 20), kind="stable")
            i = AL.apart(i[pay[i] > 0], st.kin)[:LN.LIVE]
            if len(i) < pools:
                continue
            j, x = LN.split_many(pay[None, i], others[i], size, pools)
            j, x = i[j[0]], x[0]
            said, held = pay[j] * x / (others[j] + x), st.V[j, c:c + W]
            got = (R[j, c:c + W] * x[:, None] / np.maximum(held + x[:, None], 1e-9)).sum(1)
            came.append(np.minimum(got, LUCK * said).sum() / said.sum())
        cut = len(came) // 4
        ratio = (float(np.mean(sorted(came)[cut:len(came) - cut])) * len(came) + prior * PRIOR_ROWS) / (len(came) + PRIOR_ROWS) if came else prior
        out.append([size, min(1.2, ratio), *(np.quantile(came, [0.1, 0.9]) / ratio if len(came) > 24 else (0.5, 1.6))])
    for j in range(len(out) - 2, -1, -1):
        out[j][1] = min(out[j][1], out[j + 1][1])
    return [[n, *(round(float(v), 3) for v in rest)] for n, *rest in out]


def summary(st, ft, now, crowd=None):
    """What the page shows: per number of pools and per day, estimated (as shown then), earned, market. p10, p50 and
    p90 are earned over estimated with today's correction: the range around today's estimate. at: the place among the
    big positions, and how many they are."""
    cal, checked = correction(st, now), follow(st, ft, now, crowd)
    rows = [r for r in st.track if r[0] >= now - SHOWN]
    recent = [r for r in rows if r[0] >= now - RECENT]
    w = stands([r[0] for r in recent])
    mean = lambda x, w=w: float(np.average(x, weights=w))
    row = {int(t): j for j, t in enumerate(checked["t"])}
    at, of = (np.array([x[row[r[0]]] for r in rows]) for x in (checked["at"][:, :, 1], checked["of"][:, 1]))
    new = np.array([r[0] >= now - RECENT for r in rows], dtype=bool)
    by_k = []
    for i, k in enumerate(KS):
        if not recent:
            break
        raw, was = np.array([r[3][i] for r in recent]), np.array([r[7][i] for r in recent])
        g, m = np.array([r[4][i] for r in recent]), np.array([r[2] for r in recent])
        e, q = raw * was, quantile(g / np.maximum(raw * cal[i], 1e-9), w, [0.1, 0.5, 0.9])
        by_k.append({"k": k, "est": round(mean(e), 2), "got": round(mean(g), 2), "mkt": round(mean(m), 2),
                     "under": round(mean(g < m), 3), "close": round(mean(np.abs(g / np.maximum(e, 1e-9) - 1) < 0.25), 3),
                     "p10": round(q[0], 3), "p50": round(q[1], 3), "p90": round(q[2], 3), "at": typical(at[new, i], of[new], w)})
    prev = [r for r in recent if r[5] is not None]
    was = stands([r[0] for r in prev])
    there = [crowd.places(r[0], r[0] + W * HOUR, [r[6] / checked["size"][row[r[0]]]]) for r in prev] if crowd else []
    there = [(place[0], many) if many else (np.nan, np.nan) for place, many in there]
    return {"ks": list(KS), "cal": cal, "sizes": sizes(st, now), "by_k": by_k, "days": per_day(rows, at, of), "n": len(recent),
            "soon": soon(checked, now), "hours": by_hour(checked, now), "now": running(checked),
            "live": sum(1 for r in recent if r[1]), "open": len(opened(st)),
            "from": min((r[0] for r in recent), default=None), "live_from": st.meta.get("live_from"),
            "due": min((r[0] + W * HOUR for r in opened(st) if r[1]), default=None),
            "old": {"n": len(prev), "est": round(mean([r[5] for r in prev], was), 2), "got": round(mean([r[6] for r in prev], was), 2),
                    "under": round(mean([r[6] < r[2] for r in prev], was), 3),
                    "close": round(mean([r[5] > 0 and abs(r[6] / r[5] - 1) < 0.25 for r in prev], was), 3),
                    "at": typical(*np.array(there).T, was) if there else None}
            if prev else None}


def typical(at, of, w):
    """[place, out of how many], the middle ones of some forecasts, each counting w; None when none is known."""
    ok = ~np.isnan(at)
    return [round(quantile(x[ok], np.asarray(w)[ok], [0.5])[0]) for x in (at, of)] if ok.any() else None


def quantile(x, w, q):
    """np.quantile, each value counting w."""
    j = np.argsort(x)
    x, w = np.asarray(x)[j], np.asarray(w)[j]
    at = np.cumsum(w) - w / 2
    return np.interp(q, (at - at[0]) / max(at[-1] - at[0], 1e-12), x).tolist()


def per_day(rows, at, of):
    """[day, any live one, average vote, [estimated per KS], [earned per KS], [place per KS], out of how many], the
    averages of the day's forecasts; the last two are not there when the places are not known. at, of: as in follow()."""
    days = {}
    for j, (r, w) in enumerate(zip(rows, stands([r[0] for r in rows]))):
        days.setdefault(r[0] // DAY * DAY, []).append((r, w, j))
    out = []
    for d, day in sorted(days.items()):
        rs, w, j = ([x[i] for x in day] for i in range(3))
        est, got = np.array([r[3] for r in rs]) * np.array([r[7] for r in rs]), np.array([r[4] for r in rs])
        out.append([d, int(any(r[1] for r in rs)), round(float(np.average([r[2] for r in rs], weights=w)), 1),
                    *(np.average(x, 0, w).round(1).tolist() for x in (est, got))])
        here = [typical(at[j, i], of[j], w) for i in range(len(KS))]
        if all(here):
            out[-1] += [[x[0] for x in here], here[0][1]]
    return out


def soon(ck, now):
    """The checks after 12 hours, as summary() does with the settled forecasts. then: of the splits that were under the
    average vote after 12 hours, how many and how many ended under it too; the same for the ones that were not. In
    periods of three hours: the forecasts of the same hours are nearly the same split."""
    h = SOON - 1
    ok = ~np.isnan(ck["mkt"][:, h])
    est, got, mkt, t, live = ck["est"][ok, :, h], ck["got"][ok, :, h], ck["mkt"][ok, h], ck["t"][ok], ck["live"][ok]
    at, of = ck["at"][ok, :, 0], ck["of"][ok, 0]
    new, waiting = t >= now - RECENT, ck["t"][~ok & (ck["live"] > 0)]
    mean = lambda x, w=stands(t[new]): np.average(x[new], 0, w).tolist()
    by_k = [{"k": k, "est": round(e, 2), "got": round(g, 2), "mkt": round(mean(mkt), 2), "under": round(u, 3),
              "at": typical(at[new, i], of[new], stands(t[new]))}
             for i, (k, e, g, u) in enumerate(zip(KS, mean(est), mean(got), mean(got < mkt[:, None])))] if new.any() else []
    ended = ~np.isnan(ck["mkt"][:, W - 1])
    under, w = (ck["got"] < ck["mkt"][:, None])[ended], stands(ck["t"][ended])
    for i, r in enumerate(by_k):
        a, b = under[:, i, h], under[:, i, W - 1]
        r["then"] = [round(float(w[x].sum())) for x in (a, a & b, ~a, ~a & b)]
    ones = [1.0] * len(KS)
    return {"hours": SOON, "by_k": by_k, "n": int(new.sum()), "live": int(live[new].sum()),
            "days": per_day([[int(a), int(b), m, e, g, None, None, ones] for a, b, m, e, g in zip(t, live, mkt, est, got)], at, of),
            "due": int(waiting.min()) + SOON * HOUR if len(waiting) else None}


def by_hour(ck, now):
    """The finished forecasts of the last 30 days at every hour, on average: est, got [KS][hour], mkt [hour]."""
    new = ~np.isnan(ck["mkt"][:, W - 1]) & (ck["t"] >= now - RECENT)
    if not new.any():
        return None
    w = stands(ck["t"][new])
    return {"n": int(new.sum()), **{k: np.average(ck[k][new][..., :W], 0, w).round(1).tolist() for k in ("est", "got", "mkt")}}


def running(ck):
    """The live forecasts with hours to go, as they stand now, the newest first: [time, hours gone, [part of the
    estimate due so far per KS], [earned so far per KS], average vote so far, [place per KS], out of how many], without
    the last two when the places are not known."""
    on, brief = (ck["live"] > 0) & (ck["age"] > 0) & (ck["age"] < W), lambda x: float(f"{x:.3g}")
    return [[int(ck["t"][j]), round(float(ck["age"][j]), 1), [brief(x) for x in ck["est"][j, :, W]],
             [brief(x) for x in ck["got"][j, :, W]], brief(ck["mkt"][j, W])]
            + ([ck["at"][j, :, 2].astype(int).tolist(), int(ck["of"][j, 2])] if ck["of"][j, 2] > 0 else []) for j in np.flatnonzero(on)[::-1]]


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
