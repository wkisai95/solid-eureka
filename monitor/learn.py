"""The radar learns from its own suggestions, trying every setting.

Every hour it keeps the pools it weighed for the simulation's position, with what it knew of each one then: votes,
fees of 48 hours and of the 48 before, their change, the 7-day average, the share of the 48 hours made in the best 6,
how far its last hours strayed from its 48 (the stability check), the incentives scheduled, and how much the
simulation put there. One cooldown later it writes next to them what each pool really made and the votes it had.

From those suggestions it learns in two ways:

- where the estimate went wrong: for the allocations it suggested, how much of the gap between estimated and earned
  came from the fees, the incentives and the votes, and which pools missed most;
- which settings earn most: once a day it suggests again, on the last FIT_DAYS, with the settings of the radar
  (hours of fees the estimate starts from, ceiling of the 7-day average, discount of the fees made in a few hours, competition, smallest and largest share
  per pool, trend weight, stability check, spike trim), searching them one at a time from the current ones and going
  round again until nothing earns more (all of them together would be 86 thousand). The best one is adopted for the
  simulation's «learned» position, and its two estimate settings for the page, only if it earns at least MIN_GAIN
  more than the user's own options in both halves of the period, over at least MIN_DAYS of suggestions: suggestions
  an hour apart share most of their cooldown, so a few days are only a few independent tries. The page shows it and
  can apply it to the radar with one touch; the simulation's «Radar» position keeps the user's options.
"""
import math

from . import aero as A
from . import chain as C
from . import tracker as T

HOUR = 3600
DAY = 24 * HOUR
KEEP_DAYS = 21
FIT_DAYS = 14
TOP = 25                     # pools kept per suggestion: the best by the current estimate and by the bare 48 hours
MIN_GAIN = 0.05
MIN_DAYS = 5.0
REPLAY_TOP = 20              # pools a replay allocates among: the best 20 for a tenth of the position
ROW = 15                     # fields of a pool as known when suggested; then fees, incentives and votes it really had
OLD_ROW = 11                 # suggestions kept before 22/12/2026 have no fees of 1, 6, 12 and 24 hours: as 48 there
SPACE = {                    # the values tried for each setting
    "win": (48.0, 24.0, 12.0, 6.0, 1.0),     # hours of fees the estimate starts from, brought to 48
    "cap7": (1.0, 1.25, 1.5, None),          # fees at most this times the 7-day average (None: no ceiling)
    "peak_a": (None, 1.0, 1.15, 1.3),        # fees x clamp(this - share in the best 6 hours, 0.45, 1)
    "comp": (0.0, 2.0, 3.0, 5.0),            # no pool keeps more than this times the market's yield per vote
    "min": (0.0, 5.0, 10.0, 20.0, 34.0),
    "cap": (100.0, 50.0, 34.0),
    "trend": (0.0, 25.0, 50.0),
    "stable_k": (None, 2.0, 3.0),            # stability check off, or k
    "spike_k": (None, 75.0),                 # spike trim off, or its tolerance
}


def book(tr):
    L = tr.setdefault("learn", {})
    L.setdefault("open", [])
    L.setdefault("closed", [])
    L.setdefault("params", dict(T.LEARN_DEFAULT))
    L.setdefault("at", 0)
    L.setdefault("changes", [])
    # suggestions kept before the stability, trend and spike fields were added cannot be replayed with them
    L["open"] = [e for e in L["open"] if e[2] and len(e[2][0]) in (ROW, OLD_ROW)]
    L["closed"] = [e for e in L["closed"] if e[2] and len(e[2][0]) in (ROW + 3, OLD_ROW + 3)]
    return L


def user_point(opts, params):
    """The user's options (and the estimate's current settings) as a point of SPACE."""
    return {"win": float(opts.get("win", 48)), "cap7": params.get("cap"), "peak_a": params.get("peak"),
            "comp": float(opts.get("comp", 0)),
            "min": float(opts.get("min", 0)), "cap": float(opts.get("cap", 100)),
            "trend": float(opts.get("trend", 0)),
            "stable_k": float(opts.get("stable_k", 2)) if opts.get("stable") else None,
            "spike_k": float(opts.get("spike_k", 75)) if opts.get("spike") else None}


def as_options(p):
    """A point of SPACE as the simulation's options (tracker.options keys) and the estimate's settings."""
    return {"win": p.get("win", 48.0), "comp": p["comp"], "min": p["min"], "cap": p["cap"], "trend": p["trend"],
            "stable": p["stable_k"] is not None, "stable_k": p["stable_k"] or 2.0,
            "spike": p["spike_k"] is not None, "spike_k": p["spike_k"] or 75.0,
            "cap7": p["cap7"], "peak_a": p["peak_a"]}


def _checked(state, k, now):
    """Whether the stability check can see the pool (it has hourly volume): the others stay in."""
    vh, v48 = T.MD.hourly_volume(state, k, now)
    return bool(vh and v48)


def record(tr, state, prices, now, cooldown, latest):
    """Once an hour: the pools the radar weighed for the simulation's position, as it knew them."""
    L = book(tr)
    if L["open"] and now - L["open"][-1][0] < HOUR - 120:
        return
    rows = T._inputs(state, prices, now, cooldown)
    rad = (latest or {}).get("radar") or {}
    cands, alloc = rad.get("cands") or {}, dict(rad.get("alloc") or {})
    for s, v in (latest or {}).items():
        if s != "radar":
            for k in (v.get("alloc") or {}):
                alloc.setdefault(k, 0.0)
    if not cands:
        return
    ap, size, p = state["ap"], tr["size"], L["params"]
    scale = cooldown / (48 * HOUR)
    s = size / 10
    dev = {k: abs(math.log(r)) for k, (_n, r) in T.unsteady(state, rows, now, cooldown, 1.000001)[0].items() if r > 0}
    cur, raw, change = {}, {}, {}
    mrev = map_ = cur48 = prev48 = 0.0
    for k, row in rows.items():
        f48, _f12, inc, _d, wk, pk = row[:6]
        base = f48
        if p.get("cap") is not None and wk is not None:
            base = min(base, p["cap"] * wk)
        r = max(0.0, base) * T.peak_factor(pk, p.get("peak")) * scale + inc
        mrev += r
        map_ += float(ap.get(k, 0.0))
        dd, prev = A.fee_change(state, k, now)
        change[k] = (dd, prev)
        cur48 += f48
        prev48 += prev if dd is not None and dd > -100 else f48
        if k in cands:
            cur[k], raw[k] = r, f48 * scale + inc

    def val(k, r):
        return r * s / (float(ap.get(k, 0.0)) + s)
    keep = set(sorted(cur, key=lambda k: -val(k, cur[k]))[:TOP])
    keep |= set(sorted(raw, key=lambda k: -val(k, raw[k]))[:TOP])
    keep |= {k for k in alloc if k in rows}
    out = []
    for k in keep:
        f48, f12, inc, _d, wk, pk, f1, f6, f24 = rows[k]
        dd, prev = change[k]
        out.append([k, round(float(ap.get(k, 0.0))), round(f48, 2), None if wk is None else round(wk, 2),
                    None if pk is None else round(pk, 3), round(inc, 2), round(alloc.get(k, 0.0), 2),
                    round(cands[k][1]) if k in cands else round(float(ap.get(k, 0.0))),
                    None if dd is None or dd <= -100 else round(dd, 1), round(prev, 2),
                    round(dev.get(k, 0.0), 4) if k in dev or _checked(state, k, now) else None,
                    round(f1, 2), round(f6, 2), round(f12, 2), round(f24, 2)])
    dm = (cur48 / prev48 - 1) * 100 if prev48 > 0 else 0.0
    L["open"].append([now, round(mrev / map_, 12) if map_ > 0 else 0.0, out, dict(p),
                      float(T.options().get("comp", 0)), round(dm, 2)])


def _votes(state, tr, k, t, end, fallback):
    ah = state.get("ap_hist") or {}
    vs = []
    for h in range(t - t % HOUR + HOUR, end, HOUR):
        v = (ah.get(str(h)) or {}).get(k)
        if v is None:
            v = ((tr.get("pool_hist") or {}).get(k) or {}).get(str(h), [None, None])[1]
        if v is not None:
            vs.append(float(v))
    return sum(vs) / len(vs) if vs else float(fallback)


def settle(tr, state, prices, now, cooldown):
    """The suggestions one cooldown old get what their pools really made and the votes they really had."""
    L = book(tr)
    still = []
    for e in L["open"]:
        t = e[0]
        if now < t + cooldown:
            still.append(e)
            continue
        rows = []
        for r in e[2]:
            k = r[0]
            fees = A.fees_usd(state, k, t, t + cooldown)
            inc = A.incentive_usd(state, prices, k, t, t + cooldown)
            rows.append(r + [round(fees, 2), round(inc, 2), round(_votes(state, tr, k, t, t + cooldown, r[1]))])
        L["closed"].append([t, e[1], rows] + e[3:])
    L["open"] = still
    cut = now - KEEP_DAYS * DAY
    L["closed"] = [c for c in L["closed"] if c[0] >= cut]


def _fees_win(r, win):
    """The fees of the window win brought to 48 hours, from a kept row (48 hours for rows kept before 22/12)."""
    if win == 48 or len(r) < ROW:
        return r[2]
    f1, f6, f12, f24 = r[11], r[12], r[13], r[14]
    return {24: f24 * 2, 12: f12 * 4, 6: f6 * 8, 1: f1 * 48}.get(int(win), r[2])


def _estimate(r, p, scale, dm):
    """A pool's expected revenue over the cooldown with the settings p, from what was known (row r)."""
    wk, pk, inc, d, prev = r[3], r[4], r[5], r[8], r[9]
    base = _fees_win(r, p.get("win", 48.0)) * (1 + p["trend"] / 100 * max(-100.0, min(200.0, d or 0.0)) / 100)
    if p["spike_k"] is not None and d is not None:
        if d > dm + p["spike_k"] / 100 * abs(dm):
            base = min(base, max(0.0, prev * (1 + dm / 100)))
    if p["cap7"] is not None and wk is not None:
        base = min(base, p["cap7"] * wk)
    return max(0.0, base) * T.peak_factor(pk, p["peak_a"]) * scale + inc


def _replay(entry, p, size, max_pools, cooldown):
    """The allocation the radar would have suggested then with the settings p: (estimated, earned)."""
    avg, rows = entry[1], entry[2]
    dm = entry[5] if len(entry) > 5 else 0.0
    scale = cooldown / (48 * HOUR)
    cands, real = {}, {}
    lk = math.log(p["stable_k"]) if p["stable_k"] is not None else None
    for r in rows:
        if lk is not None and r[10] is not None and r[10] > lk:
            continue
        rev = _estimate(r, p, scale, dm)
        if rev <= 0.01:
            continue
        a = float(r[1])
        if p["comp"] > 0 and avg > 0:
            a = max(a, rev / (p["comp"] * avg))
        cands[r[0]] = (rev, a)
        real[r[0]] = (r[-3] + r[-2], r[-1])
    s = size / 10
    top = sorted(cands, key=lambda k: -cands[k][0] * s / (cands[k][1] + s))[:REPLAY_TOP]
    cands = {k: cands[k] for k in top}
    alloc, pred = T.recommend(cands, size, max_pools, cap=p["cap"], min_pct=p["min"])
    return pred, sum(real[k][0] * x / (real[k][1] + x) for k, x in alloc.items())


def _diagnose(closed, cooldown, since):
    """For the simulation's allocations: estimated, earned, and the gap split into fees, incentives and votes."""
    scale = cooldown / (48 * HOUR)
    tot = {"est": 0.0, "real": 0.0, "fees": 0.0, "inc": 0.0, "votes": 0.0, "n": 0}
    by = {}
    for e in closed:
        if e[0] < since:
            continue
        p = e[3] if len(e) > 3 else dict(T.LEARN_DEFAULT)
        any_ = False
        for r in e[2]:
            x = r[6]
            if x <= 0:
                continue
            any_ = True
            k, f48, wk, pk, inc, a = r[0], r[2], r[3], r[4], r[5], float(r[7])
            base = min(f48, p["cap"] * wk) if p.get("cap") is not None and wk is not None else f48
            fee_est = max(0.0, base) * T.peak_factor(pk, p.get("peak")) * scale
            fees_r, inc_r, v = r[-3], r[-2], float(r[-1])
            sh_e, sh_r = x / (a + x), x / (v + x)
            d = {"est": (fee_est + inc) * sh_e, "real": (fees_r + inc_r) * sh_r, "fees": (fees_r - fee_est) * sh_e,
                 "inc": (inc_r - inc) * sh_e, "votes": (fees_r + inc_r) * (sh_r - sh_e)}
            b = by.setdefault(k, {"est": 0.0, "real": 0.0, "fees": 0.0, "inc": 0.0, "votes": 0.0, "n": 0})
            for kk, vv in d.items():
                tot[kk] += vv
                b[kk] += vv
            b["n"] += 1
        tot["n"] += any_
    worst = sorted(by.items(), key=lambda kv: kv[1]["real"] - kv[1]["est"])[:5]
    return tot, worst


def fit(tr, state, now, cooldown, max_pools, log):
    """Once a day: the last FIT_DAYS of suggestions again with other settings, searched one at a time."""
    L = book(tr)
    if now - L.get("at", 0) < DAY - 600:
        return
    L["at"] = now
    opts = T.options()
    size = tr["size"]
    logs = [c for c in L["closed"] if c[0] >= now - FIT_DAYS * DAY]
    if len(logs) > 170:
        logs = logs[::2]
    days = (logs[-1][0] - logs[0][0]) / DAY if len(logs) > 1 else 0.0
    mid = logs[len(logs) // 2][0] if logs else now
    seen = {}

    def run(p):
        key = tuple(p[k] for k in SPACE)
        if key not in seen:
            res = {"pred": 0.0, "real": 0.0, "h1": 0.0, "h2": 0.0}
            for e in logs:
                pr, got = _replay(e, p, size, max_pools, cooldown)
                res["pred"] += pr
                res["real"] += got
                res["h1" if e[0] < mid else "h2"] += got
            seen[key] = res
        return seen[key]
    user = user_point(opts, L["params"])
    best, steps = dict(user), []
    if logs:
        for _sweep in range(3):
            moved = False
            for dim, values in SPACE.items():
                here = run(best)["real"]
                scored = [(run({**best, dim: v})["real"], v) for v in dict.fromkeys(list(values) + [best[dim]])]
                top_real, top_v = max(scored, key=lambda x: x[0])
                if top_v != best[dim] and top_real > here * 1.001:
                    steps.append([dim, best[dim], top_v, round(top_real / max(here, 1e-9) - 1, 4)])
                    best[dim] = top_v
                    moved = True
            if not moved:
                break
    u, b = (run(user), run(best)) if logs else ({}, {})
    ok = bool(logs) and days >= MIN_DAYS and u["real"] > 0 and b["real"] >= u["real"] * (1 + MIN_GAIN) \
        and b["h1"] >= u["h1"] and b["h2"] >= u["h2"]
    if ok:
        prev_best = L.get("best")
        L["best"] = dict(best)
        L["params"] = {"cap": best["cap7"], "peak": best["peak_a"]}
        if prev_best != best:
            L["changes"] = (L.get("changes") or [])[-19:] + [[now, prev_best or user, dict(best),
                                                              round(b["real"] / u["real"] - 1, 4)]]
            log(f"learn: adopted {best} ({b['real'] / u['real'] - 1:+.1%} over the user's options on {len(logs)} "
                f"suggestions)")
    # each setting alone, from the user's options: what it would have changed
    effects = []
    if logs and u.get("real"):
        for dim, values in SPACE.items():
            for v in values:
                if v != user[dim]:
                    effects.append([dim, v, round(run({**user, dim: v})["real"] / u["real"] - 1, 4)])
    tot, worst = _diagnose(L["closed"], cooldown, now - 7 * DAY)
    L["fit"] = {"at": now, "n": len(logs), "days": round(days, 2), "adopted": ok, "tried": len(seen),
                "user": user, "best": best, "steps": steps,
                "user_real": round(u.get("real", 0.0), 2), "best_real": round(b.get("real", 0.0), 2),
                "user_h": [round(u.get("h1", 0.0), 2), round(u.get("h2", 0.0), 2)],
                "best_h": [round(b.get("h1", 0.0), 2), round(b.get("h2", 0.0), 2)],
                "best_pred": round(b.get("pred", 0.0), 2), "effects": effects,
                "diag": {k: (round(v, 2) if isinstance(v, float) else v) for k, v in tot.items()},
                "worst": [[k, {kk: (round(vv, 2) if isinstance(vv, float) else vv) for kk, vv in bb.items()}]
                          for k, bb in worst]}
    log(f"learn: {len(logs)} suggestions over {days:.1f} days, {len(seen)} settings tried; the user's options "
        f"{u.get('real', 0):.0f} USD, the best {b.get('real', 0):.0f} ({'adopted' if ok else 'not adopted'})")


def strategy_options(tr, opts):
    """The «learned» position's options: the best adopted, else the user's."""
    b = (tr.get("learn") or {}).get("best")
    return {**opts, **as_options(b)} if b else dict(opts)


def summary(tr, state, now):
    """For the page: the settings in use, what the last search found and what went wrong."""
    L = tr.get("learn") or {}
    f = L.get("fit") or {}
    worst = []
    for k, b in f.get("worst") or []:
        try:
            nm = f"{A.gauge_name(state, k)} · {C.chain_short(A.chain_of(k))}"
        except Exception:
            nm = k
        worst.append({"key": k, "name": nm, **b})
    return {"params": L.get("params") or dict(T.LEARN_DEFAULT), "best": L.get("best"), "size": tr.get("size"),
            "open": len(L.get("open") or []), "closed": len(L.get("closed") or []),
            "fit": {**{k: v for k, v in f.items() if k != "worst"}, "worst": worst},
            "changes": L.get("changes") or [], "next_fit": (L.get("at") or 0) + DAY,
            "since": min((c[0] for c in L.get("closed") or []), default=None)}
