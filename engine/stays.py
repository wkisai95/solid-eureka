"""What every position earned in each pool it has voted, stay by stay, over the last five weeks.

A stay lasts from the allocation that puts a position's votes in a pool to the one that takes them out; one that only
changes how many votes are there goes on with the same stay. The monitor keeps every allocation of the last 35 days
(monitor/others.py), the store has what each pool paid in every hour and the votes it had. So a stay earned, hour by
hour, what the pool paid times the position's part of its votes; the hours of a day are then set to add up to what the
monitor credited to the position in that day, run by run (monitor/earnings.py).

Then the ranking of all the positions by what each of their allocated votes earned in the last 24, 48 and 168 hours: the
monitor's hours and days, and where these do not say enough (the 48 hours, the day the seven days start in) the hours
found here. Written in out/stays/N.json, N the thousands of the position's number: the page shows, next to a pool about
to be voted, what it paid the times before, and under a position's APR its place.

last/N.json is the little that a widget on the phone's home screen needs: what every position earned in each of the last
hours, how many votes it has and when they are free again.

Crowd is the same ranking for any stretch of the last weeks: the place a split that was only suggested would have had
among the real positions over the same hours (track.py).
"""
import bisect
import json
import os
from pathlib import Path

import numpy as np

from . import DAY, HOUR

SHARD = 1000            # position numbers per file, as in the monitor's pos/
LEAST = 100             # votes: smaller positions are left out
SINK = "0x2e67fe7bd6843e2d0095f5d02c60a7cd29a26902"      # a deallocation passes through it: nobody votes it
SLACK = (0.6, 1.6)      # how far a day may be moved to match the monitor's total
GROUPS = (10_000, 100_000)      # the rankings: positions with at least this many allocated sAERO
WINDOWS = (24, 48, 168) # hours
KNOWN = 35 * DAY        # how long the monitor keeps every allocation: before that, only the last one
LAST = 12               # hours before the one in progress in last/N.json
SAME = 1e-4             # two positions that earned the same within this share have the same place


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
    """({position: [[pool, from, to (0: still there), votes, USD, first second counted], ...]}, oldest first,
    {position: the part of the day in which the last 168 hours begin, in earnings, that falls inside them},
    {position: USD of the last 48 hours}, {position: USD of each of the last LAST hours and of the one in progress})."""
    pay, votes_in, c1 = st.F + st.I, st.V, st.col(now)
    start, two, late, newer, hourly = now - WINDOWS[-1] * HOUR, now - WINDOWS[1] * HOUR, {}, {}, {}
    credited, fading, out = (state.get("earnings") or {}).get("p") or {}, decay(state), {}
    for tid, chains in allocations(state).items():
        if max((sum(a.values()) for ev in chains.values() for _, a in ev), default=0) < LEAST:
            continue
        days, found, first, inside = {}, [], 0.0, 0.0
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
                found.append([k, a, z, v, usd, d, lo, z == now and k in open_now, usd * np.clip((end - two) / (end - t), 0, 1) if z > two else None, h])
                if d[0] <= start // DAY <= d[-1]:
                    x = d == start // DAY
                    first += float(usd[x].sum())
                    inside += float((usd[x] * np.clip((t[x] + HOUR - start) / HOUR, 0, 1)).sum())
        if first > 0:
            late[tid] = inside / first
        # the monitor's total of each full day, against the one found here
        real = {int(x) // DAY: u for x, u in ((credited.get(tid) or {}).get("d") or {}).items()}
        fix = {x: min(SLACK[1], max(SLACK[0], real[x] / u)) for x, u in days.items() if u > 0 and real.get(x)}
        rows, recent, each = [], 0.0, np.zeros(LAST + 1)
        for k, a, z, v, usd, d, lo, live, new, h in sorted(found, key=lambda r: (r[1], r[0])):
            right = np.array([fix.get(int(x), 1.0) for x in d])
            on = h >= c1 - LAST
            each[h[on] - c1 + LAST] += (usd * right)[on]
            got = float((usd * right).sum())
            recent += 0.0 if new is None else float((new * right).sum())
            last = next((r for r in reversed(rows) if r[0] == k), None)
            if last and last[2] == a:                          # the votes changed, the pool did not
                span = z - last[5]
                last[3] = (last[3] * (a - last[5]) + v * (z - a)) / max(span, 1)
                last[2], last[4], last[6] = z, last[4] + got, live
            else:
                rows.append([k, a, z, v, got, lo, live])
        newer[tid], hourly[tid] = recent, each
        if rows:
            out[tid] = [[k, a, 0 if live else z, round(v), round(got, 2), lo] for k, a, z, v, got, lo, live in rows]
    return out, late, newer, hourly


def latest(st, state, now, hourly, aero):
    """{thousands of the position's number: what last/N.json holds}: t the moment of the data, h the hour in progress, aero
    the price of AERO, m what the average vote earned in each of the last hours, in millionths of a dollar, p {position:
    [sAERO in the pools, when they are free again, [USD of each hour, the one in progress last]]}. Of a position that has
    nothing in the pools now, on its way from a chain to another, the sAERO of its last allocation."""
    from monitor.report import cooldown_end
    c1, size, free, files = st.col(now), {}, {}, {}
    for cs in (state.get("chains") or {}).values():
        wait = int((cs.get("params") or {}).get("cooldown") or 47 * HOUR)
        for tid, t in (cs.get("tokens") or {}).items():
            if t.get("a"):
                size[tid] = size.get(tid, 0.0) + sum(t["a"].values())
                free[tid] = max(free.get(tid, 0), cooldown_end(t, wait))
    hours = slice(max(0, c1 - LAST), c1 + 1)
    mean = (st.F[:, hours].sum(0) + st.I[:, hours].sum(0)) / np.maximum(st.V[:, hours].sum(0), 1.0)
    brief = lambda x: float(f"{x:.3g}")
    books = allocations(state)
    for tid, each in hourly.items():
        f = files.setdefault(int(tid) // SHARD, {"t": int(now), "h": st.ts(c1), "aero": aero, "m": [brief(x * 1e6) for x in mean], "p": {}})
        was = size.get(tid) or max((t, sum(a.values())) for events in books[tid].values() for t, a in events if a)[1]
        f["p"][tid] = [round(was), free.get(tid, 0), [brief(x) for x in each]]
    return files


def ranking(state, late, two, now):
    """({position: [[place in each window], ...] per group}, [[[positions, half way, first tenth], ...] per window] per
    group). The place is by what an allocated sAERO earned per second, 1 the best, the same for who earned the same; a
    position smaller than the group gets the one it would have, and None is for who has been earning, or allocated, for
    less than half the window. The two amounts are what the position half way down and the last of the first tenth
    earned, in USD a year per sAERO."""
    from monitor import earnings as E
    book, alloc, last = state.get("earnings") or {}, {}, {}        # two, late: what stays() found
    for cs in (state.get("chains") or {}).values():
        for tid, t in (cs.get("tokens") or {}).items():
            alloc[tid] = alloc.get(tid, 0.0) + sum((t.get("a") or {}).values())
            last[tid] = max(last.get(tid, 0), int(t.get("last") or 0))
    alloc = {t: a for t, a in alloc.items() if a >= LEAST}
    h0, start = int(book.get("h0") or now - now % HOUR), now - WINDOWS[-1] * HOUR
    d0, rate = start // DAY, [{} for _ in WINDOWS]
    for tid, a in alloc.items():
        p = (book.get("p") or {}).get(tid)
        for w, n in enumerate(WINDOWS):
            if not p:                                          # it has votes in some pool and has earned nothing yet
                usd, secs = 0.0, now - max(last[tid], now - n * HOUR)
            elif n == WINDOWS[-1]:
                usd = sum(v * (late.get(tid, 1 - start % DAY / DAY) if int(k) // DAY == d0 else 1)
                          for k, v in p["d"].items() if int(k) // DAY >= d0)
                secs = now - max(start, int(p["s"]))
            elif n == WINDOWS[1]:
                usd, secs = two.get(tid, 0.0), now - max(now - n * HOUR, int(p["s"]))
            else:
                usd, secs = E.windows(p, now, h0)[n]
            if secs >= n * HOUR / 2:
                rate[w][tid] = usd / secs / a
    places, groups = {t: [[None] * len(WINDOWS) for _ in GROUPS] for t in alloc}, []
    for g, least in enumerate(GROUPS):
        groups.append([])
        for w, r in enumerate(rate):
            line = sorted(v for t, v in r.items() if alloc[t] >= least)
            n = len(line)
            at = lambda i: float(f"{line[max(0, n - 1 - i)] * 365 * DAY:.5g}") if n else 0.0
            groups[g].append([n, at(n // 2), at(max(0, -(-n // 10) - 1))])
            for t, v in r.items():
                places[t][g][w] = n - bisect.bisect_right(line, v * (1 + SAME)) + 1
    return places, groups


class Crowd:
    """The positions of at least `least` votes, hour by hour in the last weeks: what they made, how many votes they had
    and for how long, added up from the start, so that any stretch is the difference of two moments."""

    def __init__(self, st, state, now, least=GROUPS[-1]):
        chains = {tid: ch for tid, ch in allocations(state).items() if max((sum(a.values()) for ev in ch.values() for _, a in ev), default=0) >= least}
        self.least, self.t0, self.now = least, st.t0, int(now)
        self.start = max(st.t0, self.now - KNOWN)
        n, c1, fading = len(chains), st.col(now), decay(state)
        pay, votes_in = st.F[:, :c1 + 1] + st.I[:, :c1 + 1], st.V[:, :c1 + 1]
        gone = (int(now) % HOUR) / HOUR
        if gone:                                # the hour in progress as if it went on like this to its end, as in track.hourly
            pay[:, c1] += st.F[:, c1] * (1 / gone - 1)
        usd, held, on = (np.zeros((n, c1 + 2)) for _ in range(3))
        self.born = np.full(n, float(now))
        for j, (tid, ch) in enumerate(chains.items()):
            for events in ch.values():
                there = np.zeros(c1 + 1)
                for m, (t, votes) in enumerate(events):
                    end, mine = events[m + 1][0] if m + 1 < len(events) else now, sum(votes.values())
                    if mine <= 0:
                        continue
                    self.born[j] = min(self.born[j], t)
                    a, z = max(t, st.t0), min(end, now)
                    if z <= a:
                        continue
                    h = np.arange(st.col(a), min(st.col(z - 1), c1) + 1)
                    lo = st.t0 + h * HOUR
                    part = np.clip(np.minimum(np.minimum(lo + HOUR, now), z) - np.maximum(lo, a), 0, None) / np.maximum(np.minimum(lo + HOUR, now) - lo, 1)
                    there[h] += part
                    held[j, h + 1] += mine * part
                    for k, v in votes.items():
                        i = st.idx.get(k)
                        if i is None or v <= 0:
                            continue
                        x = np.full(len(h), float(v))
                        if tid in fading:
                            w, loss, read, had = fading[tid]
                            x *= np.clip((w - loss * (lo - read)) / had, 0, 1)
                        usd[j, h + 1] += pay[i, h] * x / np.maximum(np.maximum(votes_in[i, h], x), 1.0) * part
                on[j, 1:] = np.maximum(on[j, 1:], np.minimum(there, 1.0))
        self.usd, self.held, self.on = (np.cumsum(x, 1) for x in (usd, held, on))

    def places(self, a, b, made):
        """(the place of each of `made`, how many positions) from second a to second b. made: what one vote of a split
        earned meanwhile. The place is by what an allocated vote earned per second, as in ranking(); only the positions
        with enough votes then, and allocated for at least half of the time. None when the positions of then are not
        known."""
        if a < self.start or b <= a or b > self.now:
            return None, 0
        at = []
        for t in (a, b):
            c, part = int(t - self.t0) // HOUR, (int(t - self.t0) % HOUR) / HOUR
            e = min(c + 1, self.usd.shape[1] - 1)
            at.append([x[:, c] + part * (x[:, e] - x[:, c]) for x in (self.usd, self.held, self.on)])
        usd, held, on = (y - x for x, y in zip(*at))
        secs = b - np.maximum(a, self.born)
        ok = (secs >= (b - a) / 2) & (on * HOUR >= (b - a) / 2)
        ok &= held >= self.least * np.maximum(on, 1e-9) * (1 - 1e-6)      # exactly 100,000 is enough, whatever the rounding
        line = np.sort(usd[ok] * on[ok] / held[ok] / secs[ok])
        mine = np.asarray(made, dtype=float) / (b - a)
        return len(line) - np.searchsorted(line, mine * (1 + SAME), side="right") + 1, len(line)


def export(st, state, now, out, log=print, aero=None):
    """Writes stays/N.json: {generated, keys: [pool, ...], p: {position: [[pool index, from, to, votes, USD], ...]}, k:
    {position: places}, rank: {least: [sAERO, ...], hours: [...], groups}} (ranking); a stay has a sixth number when the
    hours before it are not in the store. And last/N.json (latest)."""
    found, late, two, hourly = stays(st, state, now)
    places, groups = ranking(state, late, two, now)
    files, rank = {}, {"least": GROUPS, "hours": WINDOWS, "groups": groups}
    new = lambda tid: files.setdefault(int(tid) // SHARD, {"generated": int(now), "keys": [], "p": {}, "k": {}, "rank": rank})
    for tid, at in places.items():
        new(tid)["k"][tid] = at
    for tid, rows in found.items():
        f = new(tid)
        idx = {k: i for i, k in enumerate(f["keys"])}
        for k, *_ in rows:
            if k not in idx:
                idx[k] = len(f["keys"])
                f["keys"].append(k)
        f["p"][tid] = [[idx[k], a, z, v, usd] + ([lo] if lo > a else []) for k, a, z, v, usd, lo in rows]
    write(Path(out) / "stays", files)
    write(Path(out) / "last", latest(st, state, now, hourly, aero))
    log(f"engine: {sum(map(len, found.values()))} stays of {len(found)} positions, {len(places)} in the ranking")
    return found


def write(folder, files):
    """{N: what N.json holds}, in place of what is in the folder."""
    folder.mkdir(exist_ok=True)
    for old in folder.glob("*.json"):
        if old.stem not in {str(n) for n in files}:
            old.unlink()
    for n, f in files.items():
        tmp = folder / f"{n}.tmp"
        tmp.write_text(json.dumps(f, separators=(",", ":"), allow_nan=False))
        os.replace(tmp, folder / f"{n}.json")
