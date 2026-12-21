"""The radar learns from its own suggestions.

Every hour it keeps the pools it weighed for the simulation's position, with what it knew of each one then: votes,
fees of 48 hours, fees of 7 days, share of the 48 hours made in the best 6, incentives scheduled, and how much the
simulation put there. One cooldown later it writes next to them what each pool really made and the votes it really
had. From those suggestions it learns in two ways:

- where the estimate went wrong: for the allocations it suggested, how much of the gap between estimated and earned
  came from the fees, the incentives and the votes, and which pools missed most;
- how to estimate better: once a day it suggests again, on the last 14 days, with each setting of the two numbers of
  its estimate that can be tuned (the ceiling of the 7-day average and the discount of the fees made in a few hours),
  and moves one step towards the one that would have earned most, only if that step earns at least MIN_GAIN more
  than the current setting in both halves of the period and over at least MIN_DAYS of suggestions (suggestions an hour
  apart overlap for most of their cooldown: a few days are only a few independent tries). It also says what the simulation's own options (the smallest
  share per pool, the competition) would have changed, without touching them: they are the user's.

The settings live in tr["learn"]["params"]; the simulation (tracker.candidates) and the page use them.
"""
from . import aero as A
from . import chain as C
from . import tracker as T

HOUR = 3600
DAY = 24 * HOUR
KEEP_DAYS = 21
FIT_DAYS = 14
TOP = 25                     # pools kept per suggestion: the best by the current estimate and by the bare 48 hours
CAPS = (1.0, 1.25, 1.5, None)        # fees at most this times the 7-day average (None: no ceiling)
PEAKS = (None, 1.0, 1.15, 1.3)        # fees times clamp(this - share of the best 6 hours, 0.45, 1) (None: as they are)
MIN_GAIN = 0.05
MIN_DAYS = 5.0
REPLAY_TOP = 20              # pools a replay allocates among: the best 20 for a tenth of the position


def book(tr):
    L = tr.setdefault("learn", {})
    L.setdefault("open", [])
    L.setdefault("closed", [])
    L.setdefault("params", dict(T.LEARN_DEFAULT))
    L.setdefault("at", 0)
    L.setdefault("changes", [])
    return L


def _fee(f48, wk, pk, p):
    base = f48
    if p.get("cap") is not None and wk is not None:
        base = min(base, p["cap"] * wk)
    return max(0.0, base) * T.peak_factor(pk, p.get("peak"))


def record(tr, state, prices, now, cooldown, latest):
    """Once an hour: the pools the radar weighed for the simulation's position, as it knew them."""
    L = book(tr)
    if L["open"] and now - L["open"][-1][0] < HOUR - 120:
        return
    rows = T._inputs(state, prices, now, cooldown)
    rad = (latest or {}).get("radar") or {}
    cands, alloc = rad.get("cands") or {}, rad.get("alloc") or {}
    if not cands:
        return
    ap, size, p = state["ap"], tr["size"], L["params"]
    scale = cooldown / (48 * HOUR)
    s = size / 10
    cur, raw, mrev, map_ = {}, {}, 0.0, 0.0
    for k, (f48, _f12, inc, _d, wk, pk) in rows.items():
        r = _fee(f48, wk, pk, p) * scale + inc
        mrev += r
        map_ += float(ap.get(k, 0.0))
        if k in cands:
            cur[k], raw[k] = r, f48 * scale + inc

    def val(k, r):
        return r * s / (float(ap.get(k, 0.0)) + s)
    keep = set(sorted(cur, key=lambda k: -val(k, cur[k]))[:TOP])
    keep |= set(sorted(raw, key=lambda k: -val(k, raw[k]))[:TOP])
    keep |= set(alloc)
    out = []
    for k in keep:
        f48, _f12, inc, _d, wk, pk = rows[k]
        out.append([k, round(float(ap.get(k, 0.0))), round(f48, 2), None if wk is None else round(wk, 2),
                    None if pk is None else round(pk, 3), round(inc, 2), round(alloc.get(k, 0.0), 2),
                    round(cands[k][1])])
    L["open"].append([now, round(mrev / map_, 12) if map_ > 0 else 0.0, out, dict(p),
                      float(T.options().get("comp", 0))])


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


def _replay(entry, p, min_pct, comp, size, cap_pct, max_pools, cooldown):
    """The allocation the radar would have suggested then with the setting p, and (estimated, earned)."""
    avg, rows = entry[1], entry[2]
    scale = cooldown / (48 * HOUR)
    cands, real = {}, {}
    for r in rows:
        k, a0, f48, wk, pk, inc = r[0], r[1], r[2], r[3], r[4], r[5]
        rev = _fee(f48, wk, pk, p) * scale + inc
        if rev <= 0.01:
            continue
        a = float(a0)
        if comp > 0 and avg > 0:
            a = max(a, rev / (comp * avg))
        cands[k] = (rev, a)
        real[k] = (r[8] + r[9], r[10])
    s = size / 10
    top = sorted(cands, key=lambda k: -cands[k][0] * s / (cands[k][1] + s))[:REPLAY_TOP]
    cands = {k: cands[k] for k in top}
    alloc, pred = T.recommend(cands, size, max_pools, cap=cap_pct, min_pct=min_pct)
    got = sum(real[k][0] * x / (real[k][1] + x) for k, x in alloc.items())
    return pred, got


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
            fee_est = _fee(f48, wk, pk, p) * scale
            fees_r, inc_r, v = r[8], r[9], float(r[10])
            sh_e, sh_r = x / (a + x), x / (v + x)
            est = (fee_est + inc) * sh_e
            got = (fees_r + inc_r) * sh_r
            d = {"est": est, "real": got, "fees": (fees_r - fee_est) * sh_e, "inc": (inc_r - inc) * sh_e,
                 "votes": (fees_r + inc_r) * (sh_r - sh_e)}
            for kk, vv in d.items():
                tot[kk] += vv
            b = by.setdefault(k, {"est": 0.0, "real": 0.0, "fees": 0.0, "inc": 0.0, "votes": 0.0, "n": 0,
                                  "v0": 0.0, "v1": 0.0})
            for kk, vv in d.items():
                b[kk] += vv
            b["n"] += 1
            b["v0"] += a
            b["v1"] += v
        tot["n"] += any_
    worst = sorted(by.items(), key=lambda kv: kv[1]["real"] - kv[1]["est"])[:5]
    return tot, worst


def fit(tr, state, now, cooldown, max_pools, log):
    """Once a day: the last FIT_DAYS of suggestions again, with each setting; the best one is adopted only if it
    earns MIN_GAIN more than the current in both halves, over MIN_DAYS of suggestions at least."""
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
    cur = dict(L["params"])
    comp_u, min_u = float(opts.get("comp", 0)), float(opts.get("min", 0))
    mid = logs[len(logs) // 2][0] if logs else now

    def run(p, min_pct, comp):
        res = {"pred": 0.0, "real": 0.0, "h1": 0.0, "h2": 0.0}
        for e in logs:
            pr, got = _replay(e, p, min_pct, comp, size, opts["cap"], max_pools, cooldown)
            res["pred"] += pr
            res["real"] += got
            res["h1" if e[0] < mid else "h2"] += got
        return res
    table = []
    if logs:
        for c in CAPS:
            for a in PEAKS:
                p = {"cap": c, "peak": a}
                table.append({"cap": c, "peak": a, **run(p, min_u, comp_u)})
    base = next((r for r in table if r["cap"] == cur.get("cap") and r["peak"] == cur.get("peak")), None)
    best = max(table, key=lambda r: r["real"]) if table else None

    def near(r):
        # one step at most on each of the two settings from the current ones
        try:
            return abs(CAPS.index(r["cap"]) - CAPS.index(cur.get("cap"))) <= 1 and \
                abs(PEAKS.index(r["peak"]) - PEAKS.index(cur.get("peak"))) <= 1
        except ValueError:
            return True
    step = max((r for r in table if near(r)), key=lambda r: r["real"]) if table else None
    changed = False
    if step and base and step is not base and days >= MIN_DAYS and base["real"] > 0 \
            and step["real"] >= base["real"] * (1 + MIN_GAIN) and step["h1"] >= base["h1"] and step["h2"] >= base["h2"]:
        L["params"] = {"cap": step["cap"], "peak": step["peak"]}
        L["changes"] = (L.get("changes") or [])[-19:] + [[now, cur, dict(L["params"]),
                                                          round(step["real"] / base["real"] - 1, 4)]]
        changed = True
        log(f"learn: estimate now cap {step['cap']} peak {step['peak']} (was cap {cur.get('cap')} peak "
            f"{cur.get('peak')}): {step['real'] / base['real'] - 1:+.1%} on {len(logs)} suggestions")
    # what the simulation's own options would have changed (not applied: they are the user's)
    hints = []
    if logs and base:
        p = dict(L["params"])
        for label, mp, cp in (("min10", 10.0, comp_u), ("min5", 5.0, comp_u), ("comp3", min_u, 3.0), ("comp0", min_u, 0.0)):
            if (mp, cp) == (min_u, comp_u):
                continue
            r = run(p, mp, cp)
            hints.append({"id": label, "min": mp, "comp": cp, "real": round(r["real"], 2),
                          "gain": round(r["real"] / base["real"] - 1, 4) if base["real"] > 0 else None})
    tot, worst = _diagnose(L["closed"], cooldown, now - 7 * DAY)
    L["fit"] = {"at": now, "n": len(logs), "days": round(days, 2), "changed": changed, "params": dict(L["params"]),
                "min": min_u, "comp": comp_u,
                "table": [{**{k: v for k, v in r.items() if k in ("cap", "peak")},
                           **{k: round(v, 2) for k, v in r.items() if k in ("pred", "real", "h1", "h2")}}
                          for r in sorted(table, key=lambda r: -r["real"])],
                "base": round(base["real"], 2) if base else None, "hints": hints,
                "diag": {k: (round(v, 2) if isinstance(v, float) else v) for k, v in tot.items()},
                "worst": [[k, {kk: (round(vv, 2) if isinstance(vv, float) else vv) for kk, vv in b.items()}]
                          for k, b in worst]}
    log(f"learn: {len(logs)} suggestions over {days:.1f} days; current {base['real'] if base else 0:.0f} USD, best "
        f"{best['real'] if best else 0:.0f} (cap {best['cap'] if best else '-'}, peak {best['peak'] if best else '-'})")


def summary(tr, state, now):
    """For the page: the settings in use, what the last fit found and what went wrong, in a few numbers."""
    L = tr.get("learn") or {}
    f = L.get("fit") or {}
    worst = []
    for k, b in f.get("worst") or []:
        try:
            nm = f"{A.gauge_name(state, k)} · {C.chain_short(A.chain_of(k))}"
        except Exception:
            nm = k
        worst.append({"key": k, "name": nm, **b})
    return {"params": L.get("params") or dict(T.LEARN_DEFAULT), "open": len(L.get("open") or []),
            "closed": len(L.get("closed") or []), "fit": {**{k: v for k, v in f.items() if k != "worst"}, "worst": worst},
            "changes": L.get("changes") or [], "next_fit": (L.get("at") or 0) + DAY,
            "since": min((c[0] for c in L.get("closed") or []), default=None)}
