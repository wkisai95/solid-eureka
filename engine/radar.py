"""What the previous radar worked its estimate out from, for the page's option «Calcola sull'APR».

The forecast does not use any of this. The page can put the radar's estimate in its place: the fees of the last 48, 24,
12, 6 hours or of the last one, brought to 47 hours, plus the incentives already scheduled, with the options the radar
had. Every figure comes from what the monitor publishes (latest.json), the same the radar read, so the estimate is the
same it would have made.
"""
import math

WINDOWS = (24, 12, 6, 1)
STEADY = (6, 12, 18, 24)        # hours whose APR is compared with the one of the 48 hours


def sig(x, n=4):
    return None if x is None or x != x or x in (float("inf"), float("-inf")) else float(f"{x:.{n}g}")


def window(p, n, part):
    """Fees of the last n hours: the hour under way and the n before, brought to n hours. None: no hourly fees."""
    fh = p.get("fh") or []
    if len(fh) < n + 1:
        return None if (p.get("fees48h") or 0) > 0 else 0.0
    return sum(fh[:n + 1]) * n / (n + part)


def unsteady(pools):
    """{pool: how many times the APR of its most different recent window is above or below the one of the 48 hours,
    once both have moved like the market}."""
    rows = []
    for p in pools:
        fee, fpv, vh = p.get("fees48h") or 0, p.get("fpv") or 0, p.get("vh")
        if fee <= 0 or not fpv or not vh:
            continue
        rates = {}
        for n in STEADY:
            xs = [v for v in vh[:n] if v is not None]
            if xs:
                rates[n] = sum(xs) / len(xs) * fpv
        if rates:
            rows.append((p["key"], fee / 48, (p.get("inc_next48h") or 0) / 48, rates))
    base = sum(r[1] for r in rows)
    market = {n: sum(r[3].get(n, r[1]) for r in rows) / base if base > 0 else 1.0 for n in STEADY}
    out = {}
    for k, fee, inc, rates in rows:
        worst = 0.0
        for n, rate in rates.items():
            due = fee * market[n] + inc
            r = (rate + inc) / due if due > 0 else 1.0
            worst = max(worst, abs(math.log(r)) if r > 0 else math.inf)
        out[k] = min(99.0, math.exp(min(worst, 5.0)))
    return out


def inputs(latest):
    """{pool: [fees of 48 hours, of 24, 12, 6 and of the last one, average of 7 days per 48 hours, share of the 48 hours
    made in the best 6 in a row, change in percent against the 48 hours before, fees of those, incentives of the next 48,
    unsteady()]}, None where the monitor does not know."""
    part = (int(latest.get("generated") or 0) % 3600) / 3600
    pools = [p for p in latest.get("pools") or [] if p.get("key") and not p.get("blocked")
             and ((p.get("fees48h") or 0) + (p.get("inc_next48h") or 0) > 0 or (p.get("ap") or 0) > 0)]
    off = unsteady(pools)
    return {p["key"]: [sig(p.get("fees48h") or 0)] + [sig(window(p, n, part)) for n in WINDOWS]
            + [sig(p.get("fees48_7d")), sig(p.get("fees_pk6"), 3), p.get("dfee"), sig(p.get("fees_prev48h")),
               sig(p.get("inc_next48h") or 0), sig(off.get(p["key"]), 3)] for p in pools}


def settings(tracker):
    """What the radar had learned from its own advice (monitor/learn.py): the ceiling, in times the average of 7 days,
    and where the discount of the fees made in a few hours starts."""
    p = ((tracker or {}).get("learn") or {}).get("params") or {}
    return {"cap": p.get("cap", 1.0), "peak": p.get("peak", 1.15)}
