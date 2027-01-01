"""The history the forecast learns from: one row per pool, one column per hour.

F  fees the pool earned for its voters in the hour, USD (measured on its gauge by the monitor)
V  votes in the pool during the hour (average of the readings taken in it)
I  incentives paid in the hour, USD
N  incentives already scheduled for the next 47 hours, as known in that hour, USD
P  the forecast made in that hour: what the pool should pay all its voters in the next 47 hours, USD (NaN: none kept)

Kept in out/engine.npz on the data branch; the first run starts from engine/seed.npz.
"""
import json
import os

import numpy as np

from . import DAY, HOUR, W

KEEP_DAYS = 75
BOOKS = ("F", "V", "I", "N", "P")


class Store:
    kin = None      # for every pool, what it goes up and down with (run.Names.kin); set by the run, not saved

    def __init__(self, t0, keys, books, track=None, meta=None):
        self.t0 = int(t0)
        self.keys = list(keys)
        self.idx = {k: i for i, k in enumerate(self.keys)}
        for b in BOOKS:
            setattr(self, b, books[b])
        self.track = track or []        # settled forecasts (track.py)
        self.meta = meta or {}

    # ---- shape
    @property
    def n(self):
        return self.F.shape[1]

    def col(self, ts):
        return (int(ts) - self.t0) // HOUR

    def ts(self, col):
        return self.t0 + int(col) * HOUR

    @classmethod
    def empty(cls, t0):
        t0 = int(t0) - int(t0) % HOUR
        return cls(t0, [], {b: np.full((0, 1), np.nan if b == "P" else 0.0) for b in BOOKS})

    def grow(self, keys, last_col):
        """Rows for the gauges not seen before and columns up to last_col."""
        new = [k for k in keys if k not in self.idx]
        cols = max(0, last_col + 1 - self.n)
        if not new and not cols:
            return
        for b in BOOKS:
            m = getattr(self, b)
            fill = np.nan if b == "P" else 0.0
            out = np.full((m.shape[0] + len(new), m.shape[1] + cols), fill)
            out[:m.shape[0], :m.shape[1]] = m
            if b == "V" and cols and m.shape[1]:
                out[:m.shape[0], m.shape[1]:] = m[:, -1:]      # until read, a pool's votes are the last ones known
            setattr(self, b, out)
        for k in new:
            self.idx[k] = len(self.keys)
            self.keys.append(k)

    def prune(self):
        extra = self.n - KEEP_DAYS * 24
        if extra <= 0:
            return
        for b in BOOKS:
            setattr(self, b, getattr(self, b)[:, extra:])
        self.t0 += extra * HOUR
        live = (self.F > 0).any(1) | (self.V > 0).any(1) | (self.I > 0).any(1)
        if not live.all():
            for b in BOOKS:
                setattr(self, b, getattr(self, b)[live])
            self.keys = [k for k, ok in zip(self.keys, live) if ok]
            self.idx = {k: i for i, k in enumerate(self.keys)}

    # ---- files
    def save(self, path):
        tmp = str(path) + ".tmp.npz"
        np.savez_compressed(tmp, t0=np.int64(self.t0), keys=np.array(self.keys, dtype="U64"),
                            track=np.array(json.dumps(self.track, separators=(",", ":"))),
                            meta=np.array(json.dumps(self.meta, separators=(",", ":"))),
                            **{b: _pack(getattr(self, b)) for b in BOOKS})
        os.replace(tmp, path)

    @classmethod
    def load(cls, path):
        with np.load(path, allow_pickle=False) as z:
            return cls(int(z["t0"]), [str(k) for k in z["keys"]], {b: z[b].astype(np.float64) for b in BOOKS},
                       json.loads(str(z["track"])), json.loads(str(z["meta"])))


def _pack(m):
    """float32 with about four significant digits: the file shrinks to a third and nothing downstream sees it."""
    m = np.asarray(m, dtype=np.float32)
    with np.errstate(divide="ignore", invalid="ignore"):
        e = np.floor(np.log10(np.abs(m)))
    e = np.where(np.isfinite(e), e, 0)
    s = 10.0 ** (3 - e)
    return np.where(np.isnan(m), np.nan, np.round(m * s) / s).astype(np.float32)


# ---------------------------------------------------------------- what the monitor collected

def program_flows(state, prices):
    """[(gauge, start, end, USD per second)] of the incentive programs with a known price."""
    out = []
    for p in (state.get("incentives") or {}).values():
        px = prices.get(p.get("tok"))
        if px is None or p["end"] <= p["start"]:
            continue
        dec = ((state.get("erc20") or {}).get(p["tok"]) or {}).get("dec", 18)
        out.append((p["g"], int(p["start"]), int(p["end"]), int(p["amt"]) / 10 ** dec * px / (p["end"] - p["start"])))
    return out


def scheduled(flows, start, end):
    """{gauge: USD the programs pay between start and end}."""
    out = {}
    for g, a, b, rate in flows:
        s = min(b, end) - max(a, start)
        if s > 0:
            out[g] = out.get(g, 0.0) + rate * s
    return out


def update(st, state, now, log=print):
    """Brings the history up to now from the monitor's state: the last four days of fees are written again on every
    run (the monitor corrects them when a price turns out broken), votes and incentives only for the hours not
    written yet."""
    now = int(now)
    acc, ap = state.get("acc") or {}, state.get("ap") or {}
    prices = {k: v[0] for k, v in (state.get("prices") or {}).items() if v and v[0]}
    flows = program_flows(state, prices)
    first, hc = st.n, st.col(now)
    if hc < 0:
        raise ValueError("the history starts after now")
    st.grow(sorted(set(acc) | set(ap) | {f[0] for f in flows}), hc)

    # fees: the monitor's hourly book holds the last 100 hours
    lo = max(0, hc - 95)
    st.F[:, lo:hc + 1] = 0.0
    for k, hours in acc.items():
        i = st.idx[k]
        for h, usd in hours.items():
            c = st.col(int(h))
            if lo <= c <= hc and usd > 0:
                st.F[i, c] = usd

    # votes: the average of the hour's readings (a relay that leaves and comes back within minutes weighs little);
    # hours without a reading keep the last votes, or the monitor's own hourly record when it has them
    book = (state.get("tracker") or {}).get("pool_hist") or {}
    for c in range(first, hc):
        h = str(st.ts(c))
        for k, hours in book.items():
            v = hours.get(h)
            if v and k in st.idx:
                st.V[st.idx[k], c:] = float(v[1])
    m = st.meta.get("readings") or [0, 0, 0]          # [hour, readings in it, when the last one was taken]
    same = m[0] == st.ts(hc)
    if not (same and m[2] == now):
        cur = np.zeros(len(st.keys))
        for k, a in ap.items():
            cur[st.idx[k]] = float(a)
        r = m[1] if same else 0
        st.V[:, hc] = (st.V[:, hc] * r + cur) / (r + 1)
        st.meta["readings"] = [st.ts(hc), r + 1, now]

    # incentives: paid in each hour, and scheduled for the next 47
    for c in range(min(first, hc), hc + 1):
        a = st.ts(c)
        st.I[:, c] = 0.0
        for k, usd in scheduled(flows, a, a + HOUR).items():
            st.I[st.idx[k], c] = usd
    st.N[:, hc] = 0.0
    for k, usd in scheduled(flows, now, now + W * HOUR).items():
        st.N[st.idx[k], hc] = usd
    for c in range(first, hc):
        for k, usd in scheduled(flows, st.ts(c), st.ts(c) + W * HOUR).items():
            st.N[st.idx[k], c] = usd
    st.prune()
    log(f"engine: history {len(st.keys)} pools, {st.n / 24:.1f} days, {max(0, hc - first + 1)} new hours")
    return st.col(now)
