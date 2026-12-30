"""Paper allocation of a fixed sAERO size, with the Radar's method.

About every 15 minutes it records the allocation the Radar would recommend now and what that allocation
is expected to earn during one cooldown. Each of these allocations is then followed for the whole cooldown with the
fees and incentives that really arrive, diluted by the real allocation of everybody else, so over time it shows how
the method and its pools really pay. It follows the options loaded from the page: largest and smallest share per
pool, chains, excluded pools and searches, volume spikes, trend and competition. (The first versions also simulated
four other methods; prune() drops what is left of them.)
"""
import heapq
import math
import re
import statistics

from . import aero as A
from . import big as BG
from . import bluechip as B
from . import others as O
from . import chain as C
from . import marketdata as MD

HOUR = 3600
DAY = 86400
HIST_HOURS = 8 * 24
DAILY_DAYS = 90
CLOSED_DAYS = 30
PERF_DAYS = 30
SAVE_EVERY = 12 * 60        # at least this long between two saved recommendations: a run starts every 5 minutes, and
#                             a recommendation follows its cooldown for days (three times as many would weigh the state)
STRATEGIES = {"radar": "Radar", "learned": "Radar imparato"}   # the user's options; the best learn.py found
OPTIONS = {}        # the page's options loaded into the simulations (state["options"]), set by main
DEFAULT_OPTIONS = {"cap": 100, "min": 0, "chains_off": [], "excl": [], "rules": [], "spike": False, "spike_k": 75,
                   "trend": 0, "comp": 3, "stable": False, "stable_k": 2, "others": False, "week": True, "peak": True,
                   "win": 48, "blue": False}
STABLE_WINDOWS = (6, 12, 18, 24)
KEY_RE = re.compile(r"\d{1,7}:0x[0-9a-f]{40}")


def prune(tr):
    """Drops the records of the methods that are no longer simulated; returns their names."""
    gone = set()
    for part in ("open", "closed", "virtual", "perf"):
        d = tr.get(part)
        if isinstance(d, dict):
            for k in [k for k in d if k not in STRATEGIES]:
                del d[k]
                gone.add(k)
    return sorted(gone)


def new_tracker(size, now):
    return {"v": 1, "size": size, "start": now, "last": 0, "open": {s: [] for s in STRATEGIES},
            "closed": {s: [] for s in STRATEGIES}, "virtual": {}, "pool_hist": {}, "pool_daily": {},
            "pool_reco": {}, "perf": {}}


# ---------------------------------------------------------------- options from the page

def parse_options(raw):
    """The page's options, checked: anything out of range is refused rather than guessed."""
    if not isinstance(raw, dict):
        raise ValueError("options must be an object")
    o = {k: (list(v) if isinstance(v, list) else v) for k, v in DEFAULT_OPTIONS.items()}

    def num(k, lo, hi, cast):
        if raw.get(k) is None:
            return
        v = cast(raw[k])
        if not lo <= v <= hi:
            raise ValueError(f"{k} out of range")
        o[k] = v

    num("cap", 1, 100, int)
    num("min", 0, 50, int)
    num("spike_k", 0, 1000, float)
    num("trend", 0, 100, float)
    num("comp", 0, 50, float)
    num("stable_k", 1.1, 100, float)
    if "spike" in raw:
        o["spike"] = bool(raw["spike"])
    if "stable" in raw:
        o["stable"] = bool(raw["stable"])
    if "others" in raw:
        o["others"] = bool(raw["others"])
    if "week" in raw:
        o["week"] = bool(raw["week"])
    if "peak" in raw:
        o["peak"] = bool(raw["peak"])
    if "blue" in raw:
        o["blue"] = bool(raw["blue"])
    if "win" in raw:
        try:
            w = int(float(raw["win"]))
        except (TypeError, ValueError):
            w = 48
        o["win"] = w if w in WINDOWS else 48
    for k, limit in (("chains_off", 20), ("excl", 3000), ("rules", 100)):
        v = raw.get(k)
        if v is not None and (not isinstance(v, list) or len(v) > limit):
            raise ValueError(f"{k} must be a list of at most {limit} items")
    names = set(C.CHAIN_SHORT.values())
    o["chains_off"] = sorted({str(x) for x in raw.get("chains_off") or [] if str(x) in names})
    o["excl"] = sorted({str(x).lower() for x in raw.get("excl") or [] if KEY_RE.fullmatch(str(x).lower())})
    rules = []
    for x in raw.get("rules") or []:
        t = " ".join(str(x).split())[:80]
        if t and t.lower() not in [r.lower() for r in rules]:
            rules.append(t)
    o["rules"] = rules
    return o


def options():
    return {**DEFAULT_OPTIONS, **{k: v for k, v in OPTIONS.items() if k in DEFAULT_OPTIONS}}


def describe_options(o):
    parts = [f"max {o['cap']}%" if o["cap"] < 100 else "no max", f"min {o['min']}%" if o["min"] else "no min"]
    if o["chains_off"]:
        parts.append("without " + ", ".join(o["chains_off"]))
    if o["excl"] or o["rules"]:
        parts.append(f"{len(o['excl'])} pools and {len(o['rules'])} searches excluded")
    if o.get("blue"):
        parts.append("bluechip pools only (ETH, BTC and major stablecoins on both sides)")
    if o["spike"]:
        parts.append(f"volume spikes trimmed, incentives kept (tolerance {o['spike_k']:g}%)")
    if o.get("stable"):
        parts.append(f"unsteady APR left out (a window more than {o['stable_k']:g}x away from 48 hours, "
                     f"against the market)")
    if o.get("week", True):
        parts.append("fees at most the pool's average of the last 7 days")
    if o.get("peak", True):
        parts.append("fees made in a few hours discounted")
    if int(o.get("win", 48)) != 48:
        parts.append(f"fees of the last {int(o['win'])} hours")
    parts.append(f"radar trend {o['trend']:g}%, competition {o['comp']:g}x")
    if o.get("others"):
        parts.append("votes of the other allocators forecast (others.py) where there is a forecast")
    return ", ".join(parts)


def _hay(state, k, blue=None, prot=None):
    """What the page's search looks in: name, kind and chain, «bluechip» on the bluechip pools and «protocollo» on
    those where the protocol's relays hold at least half of the votes (the page's hayOf)."""
    m = state["gauges"].get(k) or {}
    kind = m.get("kind") if m.get("kind") not in (None, "?") else ""
    tag = " bluechip" if blue is not None and k in blue else ""
    ap = float(state["ap"].get(k, 0.0))
    if prot and ap > 0 and prot.get(k, 0.0) >= 0.5 * ap:
        tag += " protocollo"
    return f"{A.gauge_name(state, k)} {kind} {C.chain_short(A.chain_of(k))}{tag}".lower()


def rule_hit(hay, rule):
    """The page's search: every word of it appears in the pool's name, kind or chain."""
    words = rule.lower().split()
    return bool(words) and all(w in hay for w in words)


def excluded(state, keys, opts):
    """Pools the options leave out: chains switched off, pools unticked, saved searches, and with «bluechip only»
    every pool that is not one."""
    off = set(opts.get("chains_off") or [])
    excl = set(opts.get("excl") or [])
    rules = opts.get("rules") or []
    blue = B.blue_keys(state)
    prot = BG.protocol_votes(state) if rules else None
    out = set()
    for k in keys:
        if k in excl or C.chain_short(A.chain_of(k)) in off or (opts.get("blue") and k not in blue):
            out.add(k)
        elif rules and any(rule_hit(_hay(state, k, blue, prot), r) for r in rules):
            out.add(k)
    return out


def spikes(state, keys, now, tolerance):
    """Pools whose fees of the last 48 hours rose more than the whole market's change plus the tolerance.

    The threshold is the market's change plus tolerance% of it: market +50% and tolerance 75% flag pools above
    +87.5%. Pools without a change (short history, or almost no fees before) count as unchanged.
    Returns ({pool: fees of the 48 hours before}, (market change, threshold)).
    """
    cur_sum = prev_sum = 0.0
    changes, prevs = {}, {}
    for k in keys:
        cur = A.fees_usd(state, k, now - 48 * HOUR, now + HOUR)
        d, prev = A.fee_change(state, k, now)
        cur_sum += cur
        if d is not None and d > -100:
            changes[k] = d
            prevs[k] = prev
            prev_sum += prev
        else:
            prev_sum += cur
    if not changes or prev_sum <= 0:
        return {}, None
    dm = (cur_sum / prev_sum - 1) * 100
    thr = dm + tolerance / 100 * abs(dm)
    return {k: prevs[k] for k, d in changes.items() if d > thr}, (round(dm, 1), round(thr, 1))


def _gap(ratio):
    return math.inf if ratio <= 0 else abs(math.log(ratio))


_UNSTEADY = {}


def unsteady(state, rows, now, cooldown, k):
    """Pools whose revenue per hour over the last 6, 12, 18 or 24 hours is more than k times above or below their
    last 48 hours, moved like the whole market. Returns ({pool: (window in hours, ratio)}, {window: market ratio}).

    A window's fees are its hourly traded volume (DexScreener snapshots) at the pool's fees per dollar traded over 48
    hours, because fee transfers arrive in batches on some chains. Incentives count at the rate scheduled for the
    next cooldown in every window, so a pool paid mostly by incentives moves little. The market ratio is the same
    comparison for the fees of every pool with hourly volume: a quiet Sunday lowers every pool and moves none of
    them out. Pools without hourly volume cannot be checked and stay in.
    """
    tag = (id(state), now, cooldown, k)
    if _UNSTEADY.get("tag") == tag:
        return _UNSTEADY["out"]
    per = {}
    for key, (f48, _f12, inc, *_) in rows.items():
        if f48 <= 0:
            continue
        vh, v48 = MD.hourly_volume(state, key, now)
        if not vh or not v48:
            continue
        fpv = min(0.01, f48 / v48)
        rates = {}
        for n in STABLE_WINDOWS:
            xs = [v for v in vh[:n] if v is not None]
            if xs:
                rates[n] = sum(xs) / len(xs) * fpv
        if rates:
            per[key] = (f48 / 48, inc / (cooldown / HOUR), rates)
    base = sum(f for f, _, _ in per.values())
    out, mkt = {}, {}
    if base > 0:
        mkt = {n: sum(r.get(n, f) for f, _, r in per.values()) / base for n in STABLE_WINDOWS}
        for key, (f, i, rates) in per.items():
            worst = None
            for n, rate in rates.items():
                expected = f * mkt[n] + i
                ratio = (rate + i) / expected if expected > 0 else 1.0
                if worst is None or _gap(ratio) > _gap(worst[1]):
                    worst = (n, ratio)
            if worst and _gap(worst[1]) > math.log(k):
                out[key] = (worst[0], round(worst[1], 3))
    res = (out, {n: round(v, 3) for n, v in mkt.items()})
    _UNSTEADY.clear()
    _UNSTEADY.update({"tag": tag, "out": res})
    return res


# ---------------------------------------------------------------- recommendation

_INPUTS = {}


def _inputs(state, prices, now, cooldown):
    """Per pool, once per run: fees of 48 and 12 hours, incentives over the next cooldown, fee change, fees of the
    last 7 days per 48 hours (None for a new pool), share of the 48 hours' fees in the best 6, fees of the last hour,
    6 hours and 24 hours (the windows the option «win» estimates from)."""
    tag = (id(state), now, cooldown)
    if _INPUTS.get("tag") != tag:
        keys = set(state["fees"]) | set(state.get("acc") or {}) | {p["g"] for p in state["incentives"].values()}
        rows = {}
        for k in keys:
            rows[k] = (A.fees_usd(state, k, now - 48 * HOUR, now + HOUR),
                       A.fees_usd(state, k, now - 12 * HOUR, now + HOUR),
                       A.incentive_usd(state, prices, k, now, now + cooldown),
                       A.fee_change(state, k, now)[0],
                       A.fees_week(state, k, now),
                       A.fees_peak6(state, k, now),
                       A.fees_usd(state, k, now - HOUR, now + HOUR),
                       A.fees_usd(state, k, now - 6 * HOUR, now + HOUR),
                       A.fees_usd(state, k, now - 24 * HOUR, now + HOUR))
        _INPUTS.clear()
        _INPUTS.update({"tag": tag, "rows": rows})
    return _INPUTS["rows"]


LEARN_DEFAULT = {"cap": 1.0, "peak": 1.15}
WINDOWS = (48, 24, 12, 6, 1)   # hours of fees the estimate can start from, brought to 48 (option «win»)


def window_fees(row, win):
    """The fees of the window win brought to 48 hours, from an _inputs row."""
    f48, f12, f1, f6, f24 = row[0], row[1], row[6], row[7], row[8]
    return {48: f48, 24: f24 * 2, 12: f12 * 4, 6: f6 * 8, 1: f1 * 48}.get(int(win), f48)   # the estimate's settings until learn.py has learned better ones


def learned(state):
    """The estimate's settings learned from the radar's own suggestions (learn.py): the ceiling as a multiple of the
    7-day average and the peak discount's start (None: off)."""
    p = ((state.get("tracker") or {}).get("learn") or {}).get("params") or {}
    return {**LEARN_DEFAULT, **p}


def strategy_options(tr, s):
    """The options of a simulated position: «radar» the user's, «learned» the best settings learn.py adopted (the
    user's until then)."""
    o = options()
    b = (tr.get("learn") or {}).get("best") if s == "learned" else None
    if not b:
        return o
    return {**o, "comp": b["comp"], "min": b["min"], "cap": b["cap"], "trend": b["trend"], "win": b.get("win", 48),
            "stable": b["stable_k"] is not None, "stable_k": b["stable_k"] or 2.0,
            "spike": b["spike_k"] is not None, "spike_k": b["spike_k"] or 75.0,
            "cap7": b["cap7"], "peak_a": b["peak_a"]}


def peak_factor(pk, a=1.15):
    """What the fees of a pool count when a share pk of its 48 hours' fees came in its best 6 hours: with a = 1.15,
    all up to 15%, down to 45% from 70% on (on 11-15/12/2026, hour by hour, the radar's picks made 4-11% more with
    it). a is learned (learn.py); None: no discount."""
    if a is None or pk is None:
        return 1.0
    return max(0.45, min(1.0, a - pk))


def candidates(state, prices, now, cooldown, opts=None):
    """{gauge: (expected revenue during one cooldown in USD, allocation of everybody else)}, within the options:
    the Radar's method, with its trend weight and its competition."""
    opts = opts if opts is not None else options()
    ap = state["ap"]
    rows = _inputs(state, prices, now, cooldown)
    allowed = set(rows) - excluded(state, rows, opts)
    if opts.get("stable"):
        allowed -= set(unsteady(state, rows, now, cooldown, float(opts.get("stable_k", 2)))[0])
    spiked, dm = {}, 0.0
    if opts.get("spike"):
        spiked, mk = spikes(state, rows, now, float(opts.get("spike_k", 75)))
        dm = mk[0] if mk else 0.0
    out, mkt_rev, mkt_ap = {}, 0.0, 0.0
    w = float(opts.get("trend", 0)) / 100
    week, peak, win = opts.get("week", True), opts.get("peak", True), int(opts.get("win", 48))
    lp = learned(state)
    if "cap7" in opts:
        lp = {"cap": opts["cap7"], "peak": opts.get("peak_a")}
    for k, row in rows.items():
        f48, f12, inc, d, wk, pk = row[:6]
        # the fee part: the chosen window brought to 48 hours, following its 48-hour change as much as the trend
        # weight says; incentives are scheduled
        base = window_fees(row, win) * (1 + w * max(-100.0, min(200.0, d or 0.0)) / 100)
        if k in spiked:
            # a spike rarely repeats: fees go back to the 48 hours before, moved like the market; incentives stay
            base = min(base, max(0.0, spiked[k] * (1 + dm / 100)))
        if week and wk is not None and lp.get("cap") is not None:
            # nor does a burst: the fees count at most as the pool's average of the last 7 days times the learned
            # ceiling (as on the page)
            base = min(base, lp["cap"] * wk)
        if peak and pk is not None:
            # and fees made in a few hours count less (as on the page: peak_factor, with the learned start)
            base *= peak_factor(pk, lp.get("peak"))
        rev = max(0.0, base) * cooldown / (48 * HOUR) + inc
        a = float(ap.get(k, 0.0))
        mkt_rev += rev
        mkt_ap += a
        if k not in allowed or (state["gauges"].get(k) or {}).get("ok") is False:
            continue  # left out by the options, or not activated / zero emission cap: cannot be voted
        if rev > 0.01:
            out[k] = (rev, a)
    n = float(opts.get("comp", 0))
    avg = mkt_rev / mkt_ap if mkt_ap > 0 else 0.0
    # the other allocators' votes as forecast for the next 47 hours (others.py): they replace the competition rule
    # on the pools that have a forecast
    fac = O.factors(state) if opts.get("others") else {}
    if fac:
        out = {k: (r, a * fac.get(k, 1.0)) for k, (r, a) in out.items()}
    if out and n > 0 and avg > 0:
        # other allocators come where it pays: no pool keeps more than n times the market's yield per vote
        out = {k: (r, a if k in fac else max(a, r / (n * avg))) for k, (r, a) in out.items()}
    return out


def _share(cands, k, x):
    r, a = cands[k]
    return r * x / (a + x) if x > 0 else 0.0


def _greedy(cands, keys, size, max_pools, cap_slices, slices):
    step = size / slices
    alloc, per_chain = {}, {}

    def gain(k):
        x = alloc.get(k, 0.0)
        return _share(cands, k, x + step) - _share(cands, k, x)

    heap = [(-gain(k), k) for k in keys]
    heapq.heapify(heap)
    for _ in range(slices):
        while heap:
            neg, k = heapq.heappop(heap)
            if alloc.get(k, 0.0) >= cap_slices * step - 1e-9:
                continue                         # already at the largest share allowed per pool
            c = A.chain_of(k)
            if k not in alloc and per_chain.get(c, 0) >= max_pools:
                continue
            cur = gain(k)
            if abs(-neg - cur) > 1e-9:
                heapq.heappush(heap, (-cur, k))
                continue
            if k not in alloc:
                per_chain[c] = per_chain.get(c, 0) + 1
            alloc[k] = alloc.get(k, 0.0) + step
            heapq.heappush(heap, (-gain(k), k))
            break
    return alloc


def recommend(cands, size, max_pools, cap=100, min_pct=0, slices=100):
    """Greedy marginal allocation in 1% slices; returns ({gauge: amount}, expected USD).

    max_pools is the LeafVoter limit, which applies to each chain separately. cap is the largest share of the
    position in one pool, in percent; with too few pools to place everything it grows just enough. min_pct is the smallest
    share: the pool with the smallest share under it is dropped and the slices placed again, until every pool
    reaches it (as in the Radar app).
    """
    if not cands or size <= 0:
        return {}, 0.0
    keys = [k for k, (r, a) in cands.items() if r > 0]
    alloc = {}
    for _ in range(400):
        # with too few pools for the largest share, it grows just enough to place everything
        cap_slices = max(1, int(round(cap * slices / 100)), -(-slices // max(1, len(keys))))
        alloc = _greedy(cands, keys, size, max_pools, cap_slices, slices)
        if not min_pct or len(alloc) <= 1:
            break
        small = [k for k, x in alloc.items() if x / size * 100 < min_pct - 1e-6]
        if not small:
            break
        drop = min(small, key=lambda k: (alloc[k], _share(cands, k, alloc[k])))
        keys = [k for k in keys if k != drop]
    pred = sum(_share(cands, k, x) for k, x in alloc.items())
    return alloc, pred


# ---------------------------------------------------------------- accrual

def interval_revenue(state, prices, fresh_fees, start, end):
    """USD that reached each gauge's allocators between start and end: new fee transfers + streamed incentives."""
    rev = {}
    for ts, k, usd in fresh_fees:
        if start - 2 * HOUR < ts <= end:
            rev[k] = rev.get(k, 0.0) + usd
    for k in {p["g"] for p in state["incentives"].values()}:
        r = A.incentive_usd(state, prices, k, start, end)
        if r > 0:
            rev[k] = rev.get(k, 0.0) + r
    return rev


def votes_seen(tr, state):
    """The votes each pool had over the run just ended: the larger of those read now and at the run before. A relay
    that leaves a pool and comes back within minutes, caught by one reading, left the pool almost empty for the
    whole run otherwise, and the run's fees went in full to whoever stayed (USDG/CRCL, 11/12/2026 18:00: 1000 votes
    made $9.11 there, as much as in the rest of the week). Votes that really leave count from the next run."""
    prev = tr.get("ap_prev") or {}
    ap = state["ap"]
    return {k: max(float(ap.get(k, 0.0)), float(prev.get(k, 0.0))) for k in set(ap) | set(prev)}


def _record_market(tr, state, rev, now, seen=None):
    hour = str(now - now % HOUR)
    ap = seen if seen is not None else state["ap"]
    for k, r in rev.items():
        a = float(ap.get(k, 0.0))
        h = tr["pool_hist"].setdefault(k, {})
        cur = h.get(hour, [0.0, 0.0, 0.0])
        # revenue, latest allocation, revenue that a marginal 1000 sAERO would have earned
        h[hour] = [round(cur[0] + r, 4), round(a), round(cur[2] + r * 1000 / (a + 1000), 6)]
    # roll hours older than the window into days
    cutoff = now - HIST_HOURS * HOUR
    for k, h in list(tr["pool_hist"].items()):
        for hr in [x for x in h if int(x) < cutoff]:
            v = h.pop(hr)
            day = str(int(hr) - int(hr) % DAY)
            d = tr["pool_daily"].setdefault(k, {})
            cur = d.get(day, [0.0, 0.0, 0.0])
            d[day] = [round(cur[0] + v[0], 4), v[1], round(cur[2] + v[2], 6)]
        if not h:
            del tr["pool_hist"][k]
    dcut = now - DAILY_DAYS * DAY
    for k, d in list(tr["pool_daily"].items()):
        for day in [x for x in d if int(x) < dcut]:
            d.pop(day)
        if not d:
            del tr["pool_daily"][k]


def pool_history(tr, now):
    """What every pool paid and the votes it had, hour by hour for the last HIST_HOURS: the page works out from it
    what an allocation saved on the device ("Monitora questa allocazione") really earned.
    {t0: first hour, n: hours, p: {gauge: [first hour index, [USD per hour...], [votes per hour...]]}}."""
    h1 = now - now % HOUR
    t0 = h1 - (HIST_HOURS - 1) * HOUR
    out = {}
    for k, h in tr["pool_hist"].items():
        rev, ap, last_ap = [], [], 0
        for i in range(HIST_HOURS):
            v = h.get(str(t0 + i * HOUR))
            if v:
                last_ap = v[1]
            rev.append(round(v[0], 2) if v else 0)
            ap.append(last_ap)
        if sum(rev) >= 1:
            first = next(i for i, x in enumerate(rev) if x)
            out[k] = [first, rev[first:], ap[first:]]
    return {"generated": now, "t0": t0, "n": HIST_HOURS, "p": out}


HTZC = "8453:0x0670af5d474f0ea5c972ca8f704d6a4fc11fce70"     # USDC/HTZc: HTZc read at $21 million since November


def repair_history(tr, state, log):
    """Once: what a marginal 1000 votes made, hour by hour and day by day, back to what the pool's revenue and the
    votes read at the end of the hour (or the day, and the one before) allow, with room for the moves within it
    (x1.5 an hour, x3 a day): the readings caught by a relay's passing move (see votes_seen) made some pools look
    like the best of the week. And USDC/HTZc's revenue before the fee hours put back on 15/12/2026, all made of
    HTZc's broken price (the pool's measured fees were nil every day)."""
    done = tr.setdefault("fixed", [])
    if "p1k-2026-12" not in done:
        n = 0
        for book, room in ((tr.get("pool_hist") or {}, 1.5), (tr.get("pool_daily") or {}, 3.0)):
            for k, h in book.items():
                prev = None
                for t in sorted(h, key=int):
                    v = h[t]
                    lo = min(v[1], prev) if prev is not None else v[1]
                    cap = v[0] * 1000 / (lo + 1000) * room
                    if v[2] > cap + 1e-6:
                        v[2] = round(cap, 6)
                        n += 1
                    prev = v[1]
        done.append("p1k-2026-12")
        log(f"tracker: {n} hours or days of a marginal 1000 votes brought back to the pool's revenue and votes")
    if "htzc-2026-12" not in done:
        days = ((state.get("trend") or {}).get("f") or {}).get(HTZC) or {}
        h = (tr.get("pool_hist") or {}).get(HTZC) or {}
        for t, v in h.items():
            if int(t) < 1797001200:
                h[t] = [0.0, v[1], 0.0]
        d = (tr.get("pool_daily") or {}).get(HTZC) or {}
        for t, v in d.items():
            f = float(days.get(t, 0.0))
            d[t] = [round(f, 4), v[1], round(f * 1000 / (v[1] + 1000), 6)]
        done.append("htzc-2026-12")
        log("tracker: USDC/HTZc's revenue made of a broken price taken off its history")


def repair_broken_prices(tr, now, log, limit=1e7):
    """Removes what fees priced with a broken price left in the simulation (30 Oct 2026: WBTC/USDT on Ethereum).

    No saved allocation of a few hundred thousand sAERO earns or expects 10 million USD: those snapshots, hours and
    pool buckets go, and the virtual positions that moved on such a forecast may move again on the next run.
    """
    big = lambda *xs: any(isinstance(x, (int, float)) and x > limit for x in xs)
    n = {"open": 0, "closed": 0, "perf": 0, "pool": 0, "virtual": 0}
    for st, snaps in tr["open"].items():
        keep = [x for x in snaps if not big(x[2], x[3]) and not any(big(r[1], r[2]) for r in x[1].values())]
        n["open"] += len(snaps) - len(keep)
        tr["open"][st] = keep
    for st, rows in tr["closed"].items():
        keep = [c for c in rows if not big(c[1], c[2])]
        n["closed"] += len(rows) - len(keep)
        tr["closed"][st] = keep
    for st, hours in tr.get("perf", {}).items():
        for h in [h for h, v in hours.items() if big(v[0])]:
            del hours[h]
            n["perf"] += 1
    for name, col in (("pool_hist", (0, 2)), ("pool_daily", (0, 2)), ("pool_reco", (1, 2))):
        for k, d in list(tr.get(name, {}).items()):
            for t in [t for t, v in d.items() if big(*(v[i] for i in col))]:
                del d[t]
                n["pool"] += 1
            if not d:
                del tr[name][k]
    for v in tr.get("virtual", {}).values():
        if big(v.get("pred")):
            v["until"] = now
            v["moves"] = max(0, v.get("moves", 1) - 1)
            n["virtual"] += 1
    log("tracker: removed what broken prices left: " + ", ".join(f"{k} {x}" for k, x in n.items()))
    return n


def _rewrite_hours(tr, state, prices, k, first, now):
    """The record of what pool k paid, hour by hour from the hour of `first`, written again from its fee hours and
    its incentives. Returns the hours written."""
    ap = state["ap"]
    hist = tr.setdefault("pool_hist", {}).setdefault(k, {})
    fees = A.fee_hours(state, k)
    n = 0
    for h in range(int(first) - int(first) % HOUR, now - now % HOUR + HOUR, HOUR):
        row = hist.get(str(h))
        usd = fees.get(h, 0.0) + A.incentive_usd(state, prices, k, h, min(now, h + HOUR))
        if row is None and usd <= 0:
            continue
        votes = row[1] if row else round(float(ap.get(k, 0.0)))
        hist[str(h)] = [round(usd, 4), votes, round(usd * 1000 / (votes + 1000), 6)]
        n += 1
    if not hist:
        tr["pool_hist"].pop(k, None)
    return n


def respread(tr, state, prices, spans, now, log):
    """spans: {gauge: since when} from aero.settle_accrual: fees that waited (held back, or without a price) and
    were credited in this run, spread over the hours they had waited. The record of what those pools paid took
    them all in this hour: it is written again from the fee hours, so the monitored allocations of the page and
    the forecasts trained on it see them where they belong."""
    n = sum(_rewrite_hours(tr, state, prices, k, since, now) for k, since in spans.items())
    if n:
        log(f"tracker: {n} pool hours written again for {len(spans)} pools whose fees had waited")


def repair_mispriced(tr, state, prices, diffs, now, log):
    """diffs: {gauge: {hour: USD taken off}} from aero.repair_mispriced. The simulation's record of what each of
    those pools paid (the monitored allocations of the page read it) is written again from the repaired fee hours
    and the incentives, from the first of those hours on; the same amounts come off the allocations it saved that
    hold those pools and off its virtual positions."""
    ap = state["ap"]
    n = 0
    for k, hours in diffs.items():
        n += _rewrite_hours(tr, state, prices, k, min(hours) - HOUR, now)
        a = float(ap.get(k, 0.0))
        for snaps in tr.get("open", {}).values():
            for snap in snaps:
                x = snap[1].get(k)
                if not x:
                    continue
                e = sum(d for h, d in hours.items() if h + HOUR > snap[0]) * x[0] / (a + x[0])
                e = min(e, x[2])
                x[2] = round(x[2] - e, 6)
                snap[3] = round(max(0.0, snap[3] - e), 6)
        for v in tr.get("virtual", {}).values():
            x = (v.get("alloc") or {}).get(k)
            if not x:
                continue
            x = x[0] if isinstance(x, list) else x
            for h, d in sorted(hours.items()):
                e = d * x / (a + x)
                v["usd"] = round(max(0.0, v["usd"] - e), 6)
                for hh in [hh for hh in v.get("curve", {}) if int(hh) >= h]:
                    v["curve"][hh] = round(max(0.0, v["curve"][hh] - e), 4)
    if n:
        log(f"tracker: {n} pool hours written again after a broken price")


def _reco_bucket(tr, k, day):
    return tr["pool_reco"].setdefault(k, {}).setdefault(day, [0.0, 0.0, 0.0, 0])


def accrue(tr, state, prices, fresh_fees, now, cooldown):
    last = tr.get("last") or 0
    tr["last"] = now
    if not last or now <= last:
        return {}
    rev = interval_revenue(state, prices, fresh_fees, last, now)
    ap = votes_seen(tr, state)
    tr["ap_prev"] = {k: round(float(v)) for k, v in state["ap"].items() if v}
    _record_market(tr, state, rev, now, ap)
    dt = now - last

    def earned(alloc):
        tot, per = 0.0, {}
        for k, v in alloc.items():
            r = rev.get(k)
            if not r:
                continue
            x = v[0] if isinstance(v, list) else v
            e = r * x / (float(ap.get(k, 0.0)) + x)
            per[k] = e
            tot += e
        return tot, per

    perf = tr.setdefault("perf", {})
    hour = str(now - now % HOUR)
    for s in STRATEGIES:
        still = []
        opened = tr["open"].get(s, [])
        got = 0.0
        for snap in opened:
            t, alloc, pred, real = snap[:4]
            opt_at = snap[4] if len(snap) > 4 else 0
            tot, per = earned(alloc)
            got += tot
            for k, e in per.items():
                alloc[k][2] = round(alloc[k][2] + e, 6)
            real = round(real + tot, 6)
            if now >= t + cooldown:
                day = str(t - t % DAY)
                for k, (x, pg, rg) in alloc.items():
                    b = _reco_bucket(tr, k, day)
                    b[0] += x
                    b[1] = round(b[1] + rg, 6)
                    b[2] = round(b[2] + pg, 6)
                    b[3] += 1
                tr["closed"].setdefault(s, []).append([t, round(pred, 4), round(real, 4), len(alloc), opt_at])
            else:
                still.append([t, alloc, pred, real, opt_at])
        tr["open"][s] = still
        # what all the allocations saved every run earned in this interval, and for how many position-seconds
        if opened:
            b = perf.setdefault(s, {}).setdefault(hour, [0.0, 0.0])
            b[0] = round(b[0] + got, 6)
            b[1] = round(b[1] + len(opened) * dt, 1)
        pcut = now - PERF_DAYS * DAY
        perf[s] = {h: v for h, v in (perf.get(s) or {}).items() if int(h) >= pcut}
        cut = now - CLOSED_DAYS * DAY
        tr["closed"][s] = [c for c in tr["closed"].get(s, []) if c[0] >= cut]
        v = tr["virtual"].get(s)
        if v:
            tot, _ = earned(v["alloc"])
            v["usd"] = round(v["usd"] + tot, 6)
            hour = str(now - now % HOUR)
            v["curve"][hour] = round(v["usd"], 4)
            v["hours"] = round(v.get("hours", 0) + dt / HOUR, 4)
    dcut = now - DAILY_DAYS * DAY
    for k, d in list(tr["pool_reco"].items()):
        for day in [x for x in d if int(x) < dcut]:
            d.pop(day)
        if not d:
            del tr["pool_reco"][k]
    return rev


def snapshot(tr, state, prices, now, cooldown, max_pools):
    """Records the recommendation of every strategy (one every SAVE_EVERY at most); the virtual positions rebalance
    when their cooldown ends."""
    latest = {}
    opt_at = int(OPTIONS.get("at") or 0)
    for s in STRATEGIES:
        opts = strategy_options(tr, s)
        cands = candidates(state, prices, now, cooldown, opts)
        alloc, pred = recommend(cands, tr["size"], max_pools, cap=opts["cap"], min_pct=opts["min"])
        rows = {k: [round(x, 2), round(cands[k][0] * x / (cands[k][1] + x), 6), 0.0] for k, x in alloc.items()}
        saved = tr["open"].setdefault(s, [])
        if rows and (not saved or now - saved[-1][0] >= SAVE_EVERY):
            saved.append([now, rows, round(pred, 6), 0.0, opt_at])
        latest[s] = {"pred": pred, "alloc": alloc, "cands": cands}
        v = tr["virtual"].get(s)
        if alloc and (not v or now >= v["until"]):
            if not v:
                v = tr["virtual"][s] = {"since": now, "usd": 0.0, "curve": {}, "hours": 0.0, "moves": 0}
            v["alloc"] = {k: round(x, 2) for k, x in alloc.items()}
            v["until"] = now + cooldown
            v["pred"] = round(pred, 4)
            v["moves"] = v.get("moves", 0) + 1
        if v:
            cut = str(now - DAILY_DAYS * DAY)
            v["curve"] = {h: c for h, c in v["curve"].items() if h >= cut}
    return latest


# ---------------------------------------------------------------- public summary

def _pct(x, size):
    """Share of the position in whole percent: allocations are built in 1% slices, so these add up to 100."""
    return int(round(x / size * 100)) if size else 0


def _chain_split(alloc, size):
    """sAERO and percent per chain of an allocation, largest first."""
    out = {}
    for k, x in alloc.items():
        name = C.chain_short(A.chain_of(k))
        out[name] = out.get(name, 0) + (x[0] if isinstance(x, list) else x)
    return [[n, round(v), _pct(v, size)] for n, v in sorted(out.items(), key=lambda kv: -kv[1])]


def _pool_list(state, alloc, size, cands=None):
    """Every pool of an allocation with its share in percent, largest first: what to type in the allocation form."""
    rows = []
    for k, x in alloc.items():
        x = x[0] if isinstance(x, list) else x
        row = {"n": A.gauge_name(state, k), "c": C.chain_short(A.chain_of(k)), "p": _pct(x, size), "x": round(x)}
        m = state["gauges"].get(k) or {}
        if m.get("kind") and m["kind"] != "?":
            row["k"] = m["kind"]
        if cands and k in cands:
            r, a = cands[k]
            row["usd"] = round(r * x / (a + x), 2)
        rows.append(row)
    rows.sort(key=lambda r: (-r["p"], -r["x"], r["n"]))
    return rows


def _sum_hist(tr, k, start, now):
    rev = m = 0.0
    for hr, v in (tr["pool_hist"].get(k) or {}).items():
        if int(hr) >= start:
            rev += v[0]
            m += v[2]
    for day, v in (tr["pool_daily"].get(k) or {}).items():
        if int(day) >= start - start % DAY and int(day) + DAY <= now:
            if int(day) >= start:
                rev += v[0]
                m += v[2]
    return rev, m


def _perf(tr, s, now, cooldown, size, aero_usd):
    """How the allocations saved about every 15 minutes (SAVE_EVERY) really paid, in USD a day for one position.

    24 hours and 7 days: revenue that reached every allocation still in its cooldown during that time, divided by
    the time each was held. Since the start: every saved allocation's revenue over its age.
    """
    hours = sorted((int(h), v) for h, v in ((tr.get("perf") or {}).get(s) or {}).items())

    def window(span, need_h):
        inc = pos = 0.0
        covered = 0
        for h, (i, ps) in hours:
            if h >= now - span:
                inc += i
                pos += ps
                covered += 1 if ps > 0 else 0
        return (round(inc / pos * DAY, 2) if pos > 0 and covered >= need_h else None), covered

    def apr(rate):
        return round(rate * 365 / (size * aero_usd) * 100, 2) if rate is not None and aero_usd and size else None

    r24, h24 = window(DAY, 3)
    r7, h7 = window(7 * DAY, 24)
    real = age = pred = 0.0
    saved = 0
    for snap in tr["open"].get(s, []):
        a = max(0, now - snap[0])
        real += snap[3]
        age += a
        pred += snap[2] * a / cooldown
        saved += 1
    for c in tr["closed"].get(s, []):
        real += c[2]
        age += cooldown
        pred += c[1]
        saved += 1
    r_all = round(real / age * DAY, 2) if age >= 3 * HOUR else None
    series = []
    for i, (h, _) in enumerate(hours):
        if h < now - 7 * DAY:
            continue
        inc = pos = 0.0
        for h2, (a, b) in hours[max(0, i - 23):i + 1]:
            if h2 > h - DAY:
                inc += a
                pos += b
        if pos > 0:
            series.append([h, round(inc / pos * DAY, 2)])
    return {"rate_24h": r24, "hours_24h": h24, "rate_7d": r7, "hours_7d": h7, "rate_all": r_all,
            "apr_24h": apr(r24), "apr_7d": apr(r7), "apr_all": apr(r_all),
            "real_vs_pred_all": round(real / pred, 3) if pred > 0 and age >= 3 * HOUR else None,
            "saved": saved, "series": series}


METHOD_SINCE = 1797530400    # first run of the current estimate (7-day ceiling 15/12, peaks discounted 17/12/2026)
CALIB_DAYS = 14
CALIB_MIN = 96               # closed allocations of the current estimate before their ratio replaces CALIB_DEFAULT
CALIB_DEFAULT = (0.73, 0.6, 1.15)    # real / estimate of the radar's allocations, hour by hour 11-15/12 (sum, p25, p75)


def calibration(tr, now, s="radar"):
    """What the radar's allocations really earned of their estimate: the estimate of the pools it picks runs high (the
    best of many noisy figures, and the others' votes follow them). From the simulation's allocations of the current
    estimate closed in the last CALIB_DAYS, once there are CALIB_MIN; before, from the history."""
    cur = [c for c in tr["closed"].get(s, []) if c[0] >= max(METHOD_SINCE, now - CALIB_DAYS * DAY) and c[1] > 0]
    if len(cur) >= CALIB_MIN:
        q = sorted(c[2] / c[1] for c in cur)
        f = sum(c[2] for c in cur) / sum(c[1] for c in cur)
        return {"f": round(min(1.2, max(0.3, f)), 3), "p25": round(q[len(q) // 4], 3), "p75": round(q[3 * len(q) // 4], 3),
                "n": len(cur), "src": "sim", "since": METHOD_SINCE}
    f, p25, p75 = CALIB_DEFAULT
    return {"f": f, "p25": p25, "p75": p75, "n": len(cur), "src": "history", "since": METHOD_SINCE}


def summary(tr, state, now, aero_usd, cooldown, latest):
    size = tr["size"]
    collected_h = (now - tr["start"]) / HOUR

    def apr(usd_per_day, amount):
        if not aero_usd or not amount:
            return None
        return round(usd_per_day * 365 / (amount * aero_usd) * 100, 2)

    strategies = []
    for s, label in STRATEGIES.items():
        v = tr["virtual"].get(s) or {}
        curve = sorted((int(h), c) for h, c in (v.get("curve") or {}).items())

        def gained_since(t):
            past = [c for h, c in curve if h <= t]
            base = past[-1] if past else 0.0
            return (v.get("usd", 0.0) - base) if curve else 0.0

        hrs = v.get("hours", 0.0)
        # fees reach the pools in lumps (many pools get them in a few hours a day): a daily rate needs a full day
        day_rate = v.get("usd", 0.0) / (hrs / 24) if hrs >= 24 else None
        closed = [c for c in tr["closed"].get(s, []) if c[0] >= now - 7 * DAY]
        ratio = [c[2] / c[1] for c in closed if c[1] > 0]
        reco = latest.get(s) or {}
        alloc = sorted((reco.get("alloc") or {}).items(), key=lambda kv: -kv[1])
        cands = reco.get("cands") or {}
        strategies.append({
            "id": s, "label": label,
            # for whoever follows the radar on chain: the allocation of now as shares of the position, by gauge (chain:gauge)
            "alloc": {k: round(x / size, 6) for k, x in alloc if x > 0},
            "alloc_at": now,
            "usd_total": round(v.get("usd", 0.0), 2), "hours": round(hrs, 1),
            "usd_24h": round(gained_since(now - DAY), 2) if curve else None,
            "usd_day": round(day_rate, 2) if day_rate is not None else None,
            "apr": apr(day_rate, size) if day_rate is not None else None,
            "moves": v.get("moves", 0), "until": v.get("until"),
            "holding": [[A.pool_label(state, k), round(x), _pct(x, size)] for k, x in
                        sorted((v.get("alloc") or {}).items(), key=lambda kv: -kv[1])[:20]],
            "hold": _pool_list(state, v.get("alloc") or {}, size),
            "chains": _chain_split(v.get("alloc") or {}, size),
            "curve": [[h, round(c, 2)] for h, c in curve][-24 * 30:],
            "perf": _perf(tr, s, now, cooldown, size, aero_usd),
            "closed_7d": len(closed),
            "real_vs_pred": round(statistics.median(ratio), 3) if ratio else None,
            "avg_real_47h": round(statistics.mean(c[2] for c in closed), 2) if closed else None,
            # the method's own forecast, pool by pool: (USD in one cooldown for all its voters, everybody else's votes),
            # for the pools a position of this size would earn most in, so an allocation can be priced against another
            "est": {k: [round(r, 2), round(a)] for k, (r, a) in
                    sorted(cands.items(), key=lambda kv: -kv[1][0] * size / (kv[1][1] + size))[:300]},
            "now": {"pred_47h": round(reco.get("pred", 0.0), 2),
                    "apr": apr(reco.get("pred", 0.0) / (cooldown / DAY), size),
                    "chains": _chain_split(dict(alloc), size),
                    "reco": _pool_list(state, dict(alloc), size, cands),
                    "pools": [[A.pool_label(state, k), round(x),
                               round(cands[k][0] * x / (cands[k][1] + x), 2), round(cands[k][1]), _pct(x, size)]
                              for k, x in alloc if k in cands]},
        })

    # pools over time: what a marginal 1000 sAERO earned, and how recommendations there really paid
    pools = []
    keys = set(tr["pool_hist"]) | set(tr["pool_daily"]) | set(tr["pool_reco"])
    for k in keys:
        row = {"name": A.gauge_name(state, k), "key": k, "chain": C.chain_short(A.chain_of(k)),
               "ap": round(state["ap"].get(k, 0.0))}
        any_data = False
        for label, span in (("24h", DAY), ("7d", 7 * DAY), ("30d", 30 * DAY)):
            start = max(now - span, tr["start"])
            days = (now - start) / DAY
            if days <= 0:
                continue
            rev, m = _sum_hist(tr, k, start, now)
            row[f"m1000_{label}"] = round(m / days, 4) if days >= 0.25 else None
            row[f"rev_{label}"] = round(rev, 2)
            any_data = any_data or rev > 0
        reco = tr["pool_reco"].get(k) or {}
        week = [b for d, b in reco.items() if int(d) >= now - 7 * DAY]
        if week:
            amt = sum(b[0] for b in week)
            real = sum(b[1] for b in week)
            pred = sum(b[2] for b in week)
            row["reco_n_7d"] = sum(b[3] for b in week)
            row["reco_real_1000_day"] = round(real / amt * 1000 / (cooldown / DAY), 4) if amt else None
            row["reco_real_vs_pred"] = round(real / pred, 3) if pred else None
            any_data = True
        open_n = sum(1 for s in STRATEGIES for snap in tr["open"].get(s, []) if k in snap[1])
        row["reco_open"] = open_n
        if any_data or open_n:
            for label in ("24h", "7d", "30d"):
                v = row.get(f"m1000_{label}")
                row[f"apr_{label}"] = apr(v, 1000) if v is not None else None
            # what the simulation's sAERO all there would have made in 7 days, hour by hour with the pool's votes: a big
            # position earns little where 1000 votes earn a lot (few votes), and the most in big pools
            got = sum(v[0] * size / (v[1] + size) for t, v in (tr["pool_hist"].get(k) or {}).items()
                      if int(t) >= now - 7 * DAY)
            row["size_usd_7d"] = round(got, 2)
            pools.append(row)
    # the 150 best for 1000 votes and the 150 best for the simulation's size
    by_size = sorted(pools, key=lambda r: -r["size_usd_7d"])[:150]
    pools.sort(key=lambda r: -(r.get("m1000_7d") or r.get("m1000_24h") or 0))
    keep = {r["key"] for r in pools[:150]} | {r["key"] for r in by_size}
    pools = [r for r in pools if r["key"] in keep]
    # the ranking: the longest window every method has data for
    def best(st):
        p = st["perf"]
        return p["rate_7d"] if rank_by == "7d" else p["rate_24h"] if rank_by == "24h" else p["rate_all"]
    perfs = [st["perf"] for st in strategies]
    rank_by = ("7d" if all(p["rate_7d"] is not None for p in perfs) else
               "24h" if all(p["rate_24h"] is not None for p in perfs) else "all")
    ranking = [st["id"] for st in sorted(strategies, key=lambda st: -(best(st) or -1e9))]
    opts = options()
    return {"generated": now, "size": size, "start": tr["start"], "collected_h": round(collected_h, 1),
            "options": {**opts, "at": OPTIONS.get("at")} if OPTIONS else None,
            "ranking": ranking, "rank_by": rank_by,
            "cooldown_h": round(cooldown / HOUR, 2), "aero_usd": aero_usd, "strategies": strategies,
            "calib": calibration(tr, now), "pools": pools}
