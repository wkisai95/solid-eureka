"""What every position earned in each pool it has voted, stay by stay, over the last five weeks.

A stay lasts from the allocation that puts a position's votes in a pool to the one that takes them out; one that only
changes how many votes are there goes on with the same stay. The monitor keeps every allocation of the last 35 days
(monitor/others.py), the store has what each pool paid in every hour and the votes it had. So a stay earned, hour by
hour, what the pool paid times the position's part of its votes; the hours of a day are then set to add up to what the
monitor credited to the position in that day, run by run (monitor/earnings.py).

Written in out/stays/N.json, N the thousands of the position's number: the page shows, next to a pool about to be
voted, what it paid the times before.
"""
import json
import os
from pathlib import Path

import numpy as np

from . import DAY, HOUR

SHARD = 1000            # position numbers per file, as in the monitor's pos/
LEAST = 100             # votes: smaller positions are left out
SINK = "0x2e67fe7bd6843e2d0095f5d02c60a7cd29a26902"      # a deallocation passes through it: nobody votes it
SLACK = (0.6, 1.6)      # how far a day may be moved to match the monitor's total


def stretches(events, now):
    """[(pool, votes, from, to)] of one position on one chain. events: [(time, {pool: votes})], oldest first."""
    out = []
    for n, (t, votes) in enumerate(events):
        end = events[n + 1][0] if n + 1 < len(events) else now
        if end > t:
            out.extend((k, v, t, end) for k, v in votes.items())
    return out


def allocations(state):
    """{position: {chain: [(time, {pool: votes})]}}, oldest first."""
    book = state.get("oth") or {}
    names, out = [None if g.endswith(SINK) else g for g in book.get("gi") or []], {}
    for cid, log in (book.get("log") or {}).items():
        for t, _, _, tid, votes in sorted(log, key=lambda e: (e[0], e[1], e[2])):
            out.setdefault(str(tid), {}).setdefault(cid, []).append((int(t), {names[i]: v for i, v in votes if names[i]}))
    return out


def decay(state):
    """{position: [weight, loss per second, time of the reading, votes]} of the stakes that are not permanent: what
    their votes weigh when a pool's pay is shared goes down with the time left."""
    out = {}
    for cs in (state.get("chains") or {}).values():
        for tid, pools in (cs.get("vw") or {}).items():
            votes = ((cs.get("tokens") or {}).get(tid) or {}).get("a") or {}
            for g, w in pools.items():
                if w and w[1] > 0 and votes.get(g, 0) > 0:
                    out[tid] = [*w, votes[g]]
    return out


def stays(st, state, now):
    """{position: [[pool, from, to (0: still there), votes, USD, first second counted], ...]}, oldest first."""
    pay, votes_in, c1 = st.F + st.I, st.V, st.col(now)
    credited, fading, out = (state.get("earnings") or {}).get("p") or {}, decay(state), {}
    for tid, chains in allocations(state).items():
        if max((sum(a.values()) for ev in chains.values() for _, a in ev), default=0) < LEAST:
            continue
        days, found = {}, []
        for events in chains.values():
            open_now = {k for k, v in events[-1][1].items() if v > 0}
            for k, v, a, z in stretches(events, now):
                i, lo = st.idx.get(k), max(a, st.t0)
                if i is None or v <= 0 or z <= lo:
                    continue
                h = np.arange(st.col(lo), min(st.col(z - 1), c1) + 1)
                t = st.t0 + h * HOUR
                end = np.minimum(t + HOUR, now)
                part = np.clip(np.minimum(end, z) - np.maximum(t, lo), 0, None) / np.maximum(end - t, 1)
                mine = np.full(len(h), float(v))
                if tid in fading:
                    w, loss, read, held = fading[tid]
                    mine *= np.clip((w - loss * (t - read)) / held, 0, 1)
                usd = pay[i, h] * mine / np.maximum(np.maximum(votes_in[i, h], mine), 1.0) * part
                d = t // DAY
                for x in np.unique(d):
                    days[int(x)] = days.get(int(x), 0.0) + float(usd[d == x].sum())
                found.append([k, a, z, v, usd, d, lo, z == now and k in open_now])
        # the monitor's total of each full day, against the one found here
        real = {int(x) // DAY: u for x, u in ((credited.get(tid) or {}).get("d") or {}).items()}
        fix = {x: min(SLACK[1], max(SLACK[0], real[x] / u)) for x, u in days.items() if u > 0 and real.get(x)}
        rows = []
        for k, a, z, v, usd, d, lo, live in sorted(found, key=lambda r: (r[1], r[0])):
            got = float((usd * np.array([fix.get(int(x), 1.0) for x in d])).sum())
            last = next((r for r in reversed(rows) if r[0] == k), None)
            if last and last[2] == a:                          # the votes changed, the pool did not
                span = z - last[5]
                last[3] = (last[3] * (a - last[5]) + v * (z - a)) / max(span, 1)
                last[2], last[4], last[6] = z, last[4] + got, live
            else:
                rows.append([k, a, z, v, got, lo, live])
        if rows:
            out[tid] = [[k, a, 0 if live else z, round(v), round(got, 2), lo] for k, a, z, v, got, lo, live in rows]
    return out


def export(st, state, now, out, log=print):
    """Writes stays/N.json: {generated, keys: [pool, ...], p: {position: [[pool index, from, to, votes, USD], ...]}};
    a sixth number when the hours before it are not in the store."""
    found, files = stays(st, state, now), {}
    for tid, rows in found.items():
        f = files.setdefault(int(tid) // SHARD, {"generated": int(now), "keys": [], "p": {}})
        idx = {k: i for i, k in enumerate(f["keys"])}
        for k, *_ in rows:
            if k not in idx:
                idx[k] = len(f["keys"])
                f["keys"].append(k)
        f["p"][tid] = [[idx[k], a, z, v, usd] + ([lo] if lo > a else []) for k, a, z, v, usd, lo in rows]
    folder = Path(out) / "stays"
    folder.mkdir(exist_ok=True)
    for old in folder.glob("*.json"):
        if old.stem not in {str(n) for n in files}:
            old.unlink()
    for n, f in files.items():
        tmp = folder / f"{n}.tmp"
        tmp.write_text(json.dumps(f, separators=(",", ":"), allow_nan=False))
        os.replace(tmp, folder / f"{n}.json")
    log(f"engine: {sum(map(len, found.values()))} stays of {len(found)} positions")
    return found
