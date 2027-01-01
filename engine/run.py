"""One run of the allocator, after the monitor's: python -m engine.run --out out

Reads out/state.json.gz (what the monitor collected), brings out/engine.npz up to date, checks the forecasts whose
47 hours are over, makes the new one and writes out/alloc.json for the page; then what every position earned in the
pools it has voted (out/stays/).
"""
import argparse
import gzip
import json
import os
import re
import sys
import time
import traceback
from collections import Counter
from pathlib import Path

import numpy as np

from . import DAY, HOUR, W
from . import learn as LN
from . import when as WH
from . import model as M
from . import radar as RD
from . import stays as SY
from . import store as ST
from . import track as TK

ROOT = Path(__file__).resolve().parent
CHAINS = {8453: "Base", 10: "OP", 1: "Ethereum", 42161: "Arbitrum", 57073: "Ink", 4663: "Robinhood", 5042: "Arc",
          99901: "Elysium"}
MONEY = re.compile(r"USD|DAI$|GHO|EUR|ETH$|BTC$")       # the tokens that price the others
SPARK = 28              # six-hour blocks of the last 7 days
LOG_STEP = 6 * HOUR     # the forecasts exported for the positions' check
LOG_SPAN = 5 * DAY


def chain_of(key):
    return int(key.split(":", 1)[0])


class Names:
    """Names, kinds and families of the pools, from the monitor's state."""

    def __init__(self, state):
        self.g, self.e = state.get("gauges") or {}, state.get("erc20") or {}
        self.stocks = set((state.get("stocks") or {}).get("tok") or {})
        try:
            from monitor import bluechip
            self.blue = bluechip.blue_keys(state)
        except Exception:                       # the page only loses the «bluechip» filter
            self.blue = set()

    def tokens(self, key):
        m, c = self.g.get(key) or {}, key.split(":", 1)[0]
        return [f"{c}:{m[t].lower()}" for t in ("t0", "t1") if m.get(t)]

    def name(self, key):
        t = self.tokens(key)
        if len(t) < 2:
            a = key.split(":", 1)[1]
            return a[:6] + "…" + a[-4:]
        return "/".join((self.e.get(x) or {}).get("sym") or x.split(":")[1][:6] for x in t)

    def kind(self, key):
        k = (self.g.get(key) or {}).get("kind")
        return k if k and k != "?" else ""

    def stock(self, key):
        return any(t in self.stocks for t in self.tokens(key))

    def kin(self, key):
        """What makes a pool go up and down with others: its tokens, except the ones that price all of them, and «*»
        when it holds a stock (allocate.apart)."""
        own = {((self.e.get(t) or {}).get("sym") or t).upper() for t in self.tokens(key)}
        return sorted(s for s in own if not MONEY.search(s)) + ["*"] * self.stock(key)

    def votable(self, key):
        return (self.g.get(key) or {}).get("ok") is not False


def sig(x, n=4):
    return float(f"{x:.{n}g}") if x == x and x not in (float("inf"), float("-inf")) else None


def brief(x):
    """Two digits, as short as they can be written."""
    v = sig(x, 2) or 0
    return int(v) if v == int(v) else v


def sparks(st, now, c):
    """What one vote of each pool earned per hour, in the last 28 blocks of six hours (oldest first), USD."""
    out = np.zeros((len(st.keys), SPARK))
    for b in range(SPARK):
        hi = c - 6 * (SPARK - 1 - b)
        lo = max(0, hi - 6)
        if hi <= 0:
            continue
        got = (st.F[:, lo:hi] + st.I[:, lo:hi]).sum(1)
        out[:, b] = got / np.maximum(st.V[:, lo:hi].mean(1), 1000.0) / max(1, hi - lo)
    return out


def run(out, now=None, log=print, seed=None):
    t0 = time.time()
    out = Path(out)
    with gzip.open(out / "state.json.gz", "rt") as f:
        state = json.load(f)
    latest = snapshot(out)
    now = int(now or latest.get("generated") or (state.get("tracker") or {}).get("last") or time.time())
    cfg = json.loads((ROOT.parent / "config.json").read_text())
    size = float((state.get("tracker") or {}).get("size") or (cfg.get("tracker") or {}).get("size") or 100_000)
    share = size / 10
    here, first = out / "engine.npz", ROOT / "seed.npz"
    try:
        st = ST.Store.load(here)
    except Exception as e:
        if here.exists():
            log(f"engine: {here.name} not readable ({type(e).__name__}: {str(e)[:120]}), starting from the seed")
        st = ST.Store.load(seed or first)
    c = ST.update(st, state, now, log)
    frac = (now % HOUR) / HOUR
    names = Names(state)
    stock = np.array([names.stock(k) for k in st.keys])
    net = np.array([chain_of(k) for k in st.keys])
    st.kin = [names.kin(k) for k in st.keys]

    votable = np.array([names.votable(k) for k in st.keys])
    st.meta.setdefault("live_from", now)
    if st.meta.get("model") != M.VERSION:
        remake(st, stock, net, votable, size, log)

    ft = M.Features(st, stock)
    model = M.fit(ft, share)
    learned = lessons(st, ft, model, size, votable, log)
    read = {k: int(v.get("t") or 0) for k, v in (state.get("pend") or {}).items()}      # when the monitor last read the fees of each gauge
    fresh = np.array([now - read.get(k, 0) < HOUR / 2 for k in st.keys])
    fc = M.forecast(ft, model, share, c, frac, fresh, learned.get("z"))
    pay = fc["fees"] + fc["inc"]
    allowed = votable & (pay > 0)

    old = ((state.get("tracker") or {}).get("closed") or {}).get("radar")
    done = TK.settle(st, now, old, read)
    TK.note(st, fc, net, allowed, size, now)
    ratio, miss = TK.reliability(st, now, share)
    tracked = TK.summary(st, ft, now, crowd(st, state, now, log))
    st.save(here)

    book = export(st, names, fc, ft.due(c, fresh, frac), ratio, miss, allowed, c, now, state.get("ap") or {}, latest.get("lp") or {})
    for r in book:
        if r["k"] in (latest.get("radar") or {}):
            r["o"] = latest["radar"][r["k"]]
    report = {"v": 1, "generated": now, "aero_usd": latest.get("aero_usd"), "hours": W, "size": size,
              "cooldown_h": round(cooldown(state) / HOUR, 2),
              "market": market(st, fc, c), "track": tracked, "pools": book, "radar": RD.settings(state.get("tracker")),
              "model": {"pay": [sig(x) for x in model.pay], "votes": [sig(x) for x in model.votes],
                        "bend": M.BEND, "fast": M.FAST, "slow": M.SLOW, **model.info,
                        "weekend_stocks": sig(ft.tables[0][1].mean(), 3), "weekend_others": sig(ft.tables[1][1].mean(), 3)},
              "learn": {**{k: learned.get(k) for k in ("on", "n", "variants", "upto", "proof")},
                        "levers": {k: z for (k, _), z in zip(M.LEVERS, learned.get("z") or [])}},
              "when": learned.get("when")}
    write(out / "alloc.json", report)
    write(out / "alloclog.json", forecast_log(st, now))
    try:
        SY.export(st, state, now, out, log, latest.get("aero_usd"))
    except Exception as e:                      # the page only loses «le volte che ci sei stato»
        log(f"engine: stays not written ({type(e).__name__}: {str(e)[:200]})")
    log(f"engine: {len(book)} pools, {model.info}, pay {np.round(model.pay, 2).tolist()}, {done} forecasts settled, "
        f"{tracked['open']} open, {time.time() - t0:.1f}s")
    return report


def crowd(st, state, now, log):
    """The big positions, to say which place a suggested split would have had among them."""
    try:
        return SY.Crowd(st, state, now)
    except Exception as e:                      # the page shows the checks without the places
        log(f"engine: no ranking for the checks ({type(e).__name__}: {str(e)[:200]})")


def lessons(st, ft, model, size, votable, log):
    """What the trials over so far teach (learn.py). The count is made again when one more is over, every three hours;
    until then the levers stay where they are."""
    kept = st.meta.get("lessons") or {}
    if kept.get("model") != M.VERSION or not 0.8 < (kept.get("size") or 0) / size < 1.25:
        kept = {}
    upto = max((st.ts(c) + W * HOUR for c in range(max(0, ft.T - W - LN.STEP + 1), ft.T - W + 1) if LN.starts(st, c)), default=None)
    if upto is None or (kept.get("upto"), kept.get("v")) == (upto, LN.VERSION):
        return kept
    t0 = time.time()
    try:
        new = LN.learn(ft, model, size / 10, size, votable)
    except Exception as e:                      # the forecast goes on with what it knew
        log(f"engine: nothing learned ({type(e).__name__}: {str(e)[:200]})")
        return kept
    st.meta["lessons"] = new = {**new, "v": LN.VERSION, "model": M.VERSION, "size": size, "upto": upto}
    try:
        new["when"] = WH.when(ft, model, size / 10, size, votable, new["z"])
    except Exception as e:                      # the page leaves it out
        log(f"engine: when to split again not measured ({type(e).__name__}: {str(e)[:200]})")
    moved = sorted(zip(new["z"], (k for k, _ in M.LEVERS)), key=lambda t: -abs(t[0]))[:4]
    log(f"engine: learned from {new['n']} trials of {new['variants']} variants, {time.time() - t0:.0f}s: "
        + (", ".join(f"{k} {z:+.2f}" for z, k in moved) if new["on"] else "nothing that would have paid"))
    return new


def remake(st, stock, net, votable, size, log):
    """The model is not the one the record was made with: the forecasts of the past are made again with this one. It
    takes a few minutes, once."""
    t0 = time.time()
    try:
        n = TK.redo(st, stock, net, votable, size, st.meta["live_from"])
        log(f"engine: {n} forecasts of the past made again with this model, {time.time() - t0:.0f}s")
    except Exception as e:                      # the page shows the old ones
        log(f"engine: forecasts of the past not made again ({type(e).__name__}: {str(e)[:200]})")
    st.meta["model"] = M.VERSION


def snapshot(out):
    """What the monitor published in this run: when it read the chains, the price of AERO and, per pool, the AERO its
    LPs get per $ of fees, whether more votes would add none (at the cap) and the share of the votes the protocol's
    own relays hold. The forecast does not use the last three: the page shows them."""
    try:
        d = json.loads((out / "latest.json").read_text())
        return {"generated": d.get("generated"), "aero_usd": d.get("aero_usd"),
                "lp": {p["key"]: (p.get("emf"), p.get("capd"), p.get("prot")) for p in d.get("pools") or []},
                "radar": RD.inputs(d)}
    except (OSError, ValueError, KeyError):
        return {}


def cooldown(state):
    for c in ("8453",):
        v = (((state.get("chains") or {}).get(c) or {}).get("params") or {}).get("cooldown")
        if v:
            return int(v)
    return W * HOUR


def export(st, names, fc, due, ratio, miss, allowed, c, now, held, lp):
    """The pools as the page reads them: short keys, dollars for all the voters over the next 47 hours.
    p expected pay (i: the part from incentives, dilution included; u: how many times that the pool counts when the
    votes are shared out, for what the trials taught); f and l the same hours at the short and long memory's rate,
    incentives included; d dilution; v votes, the average of this hour, dv their change in 6, 24 and 48 hours; w the
    votes at this very moment when they are not the same: a position that has just moved is only there in part in v; hr
    the check of the last 12 hours: the forecast next to what it would be without it, in how many of them the pool made
    more than expected, what was expected of each (USD, incentives included, the newest first) and of the hour in
    progress up to now; a, m and q are snapshot()'s; g what it shares with other pools, when it does (Names.kin)."""
    spark = sparks(st, now, c)
    many = Counter(x for i, kin in enumerate(st.kin) if allowed[i] for x in kin)
    past = {h: st.V[:, max(0, c - h)] for h in (6, 24, 48)}
    rows = []
    for i, k in enumerate(st.keys):
        pot, votes = fc["fees"][i] + fc["inc"][i], fc["votes"][i]
        if pot < 0.5 and votes < 1000:
            continue
        r = {"k": k, "n": names.name(k), "c": CHAINS.get(chain_of(k), str(chain_of(k))), "t": names.kind(k),
             "v": round(votes), "p": sig(pot), "f": sig(fc["fast"][i] + fc["scheduled"][i]),
             "l": sig(fc["slow"][i] + fc["scheduled"][i]), "d": sig(fc["dilution"][i], 3),
             "dv": [round(votes - past[h][i]) for h in (6, 24, 48)],
             "h": [sig(x * 1e9, 3) for x in spark[i]]}          # per vote and hour, billionths of a dollar
        if abs(float(held.get(k) or 0) - votes) > max(50.0, votes * 0.001):
            r["w"] = round(float(held.get(k) or 0))
        if fc["inc"][i] > 0:
            r["i"] = sig(fc["inc"][i])
        if abs(fc["pull"][i] - 1) >= 0.0005:
            r["u"] = sig(fc["pull"][i])
        if fc["fees"][i] > 0:
            r["hr"] = [sig(fc["lift"][i], 3), int(due[1][i]), [brief(x + st.I[i, c - 1 - h]) for h, x in enumerate(due[0][i])],
                       brief(due[2][i] + st.I[i, c] * (now % HOUR) / HOUR)]
        emf, capped, own = lp.get(k) or (None, None, None)
        if emf is not None:
            r["a"] = emf
            if capped:
                r["m"] = 1
        if own and own >= 0.005:
            r["q"] = own
        if names.stock(k):
            r["s"] = 1
        if k in names.blue:
            r["b"] = 1
        kin = [x for x in st.kin[i] if many[x] > 1]
        if kin:
            r["g"] = kin
        if not allowed[i]:
            r["x"] = 1                                          # not votable, or nothing expected
        if ratio[i] == ratio[i]:
            r["r"], r["e"] = sig(ratio[i], 3), sig(miss[i], 3)
        rows.append(r)
    rows.sort(key=lambda r: -(r["p"] or 0))
    return rows


def market(st, fc, c):
    """The whole market, USD per vote: expected in the next 47 hours, made in the last 47 hours and 7 days (per 47
    hours), and day by day."""
    votes = max(fc["votes"].sum(), 1.0)
    got, held = (st.F + st.I).sum(0), np.maximum(st.V.sum(0), 1.0)
    per = got / held
    days = []
    for d in range(60, 0, -1):
        lo, hi = c - 24 * d, c - 24 * (d - 1)
        if lo >= 0:
            days.append([st.ts(lo), sig(per[lo:hi].sum() * W / 24), round(got[lo:hi].sum())])
    return {"next": sig((fc["fees"] + fc["inc"]).sum() / votes), "last": sig(per[max(0, c - W):c].sum()),
            "week": sig(per[max(0, c - 168):c].mean() * W), "votes": round(votes),
            "pay": round((fc["fees"] + fc["inc"]).sum()), "days": days}


def forecast_log(st, now):
    """The forecasts of the last days, one every six hours: {at: [times], p: {pool: [[pay, votes], ...]}}. The page
    uses the one made when a position was allocated, to say what it was expected to earn since."""
    c1 = st.col(now)
    cols, last = [], None
    for c in range(max(0, c1 - LOG_SPAN // HOUR), c1 + 1):
        if not np.isnan(st.P[:, c]).all() and (last is None or (c - last) * HOUR >= LOG_STEP):
            cols.append(c)
            last = c
    out = {}
    for i, k in enumerate(st.keys):
        row = [[sig(st.P[i, c]) or 0, round(st.V[i, c])] for c in cols]
        if any(a for a, _ in row):
            out[k] = row
    return {"at": [st.ts(c) for c in cols], "p": out}


def write(path, obj):
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(obj, separators=(",", ":"), ensure_ascii=False, allow_nan=False))
    os.replace(tmp, path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="out")
    args = ap.parse_args()
    lines = []

    def log(msg):
        line = f"[{time.strftime('%H:%M:%S', time.gmtime())}] {msg}"
        lines.append(line)
        print(line, flush=True)
    failed = False
    try:
        run(args.out, log=log)
    except Exception:
        failed = True
        log("engine: failed: " + traceback.format_exc()[-1500:])
    try:
        Path(args.out, "engine.log").write_text("\n".join(lines) + "\n")
    except OSError:
        pass
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
