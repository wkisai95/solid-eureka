"""How fees move with the clock.

Pools of tokenized stocks trade when Wall Street does: on a weekend or a holiday they make about 60% of a working day,
and the hour of the opening bell three times a normal one. The other pools move much less (about 90% on weekends).
Two profiles (stocks, everything else) x two kinds of day (US trading day or not) x 24 hours, all in New York time,
measured on the history itself. A pool's fees are divided by its profile before they are averaged, and the average is
multiplied by the profile of the 47 hours ahead: a Friday night forecast knows that the weekend is coming.
"""
import datetime as dt
from functools import lru_cache
from zoneinfo import ZoneInfo

import numpy as np

NY = ZoneInfo("America/New_York")
UTC = dt.timezone.utc


def _easter(y):
    a, b, c = y % 19, y // 100, y % 100
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    mo, da = divmod(h + m - 7 * n + 114, 31)
    return dt.date(y, mo, da + 1)


@lru_cache(maxsize=None)
def market_holidays(y):
    """The days of the year the New York Stock Exchange stays closed, weekends aside."""
    def nth(month, weekday, n):
        d = dt.date(y, month, 1)
        return d + dt.timedelta(days=(weekday - d.weekday()) % 7 + 7 * (n - 1))

    def observed(month, day):
        d = dt.date(y, month, day)
        return d - dt.timedelta(days=1) if d.weekday() == 5 else d + dt.timedelta(days=1) if d.weekday() == 6 else d
    may31 = dt.date(y, 5, 31)
    out = {nth(1, 0, 3), nth(2, 0, 3), _easter(y) - dt.timedelta(days=2), may31 - dt.timedelta(days=may31.weekday()),
           observed(6, 19), observed(7, 4), nth(9, 0, 1), nth(11, 3, 4), observed(12, 25)}
    new_year = dt.date(y, 1, 1)
    if new_year.weekday() != 5:              # on a Saturday it is not moved to the Friday before (another year)
        out.add(observed(1, 1))
    return frozenset(out)


@lru_cache(maxsize=None)
def slot(ts):
    """(1 when Wall Street is closed all day, hour) of a moment, in New York time."""
    d = dt.datetime.fromtimestamp(int(ts), UTC).astimezone(NY)
    closed = d.weekday() >= 5 or d.date() in market_holidays(d.year)
    return int(closed), d.hour


def slots(t0, n):
    s = np.array([slot(t0 + 3600 * i) for i in range(n)], dtype=int).reshape(-1, 2)
    return s[:, 0], s[:, 1]


CAP = 6.0          # an hour counts at most this many times the pool's average: one burst is not a habit
SHRINK_DAYS = 3.0  # weight of the kind of day's own average on each of its hours
MIN_USD = 2.0      # pools under this much an hour say little about the clock


def profile(F, closed, hour):
    """Relative fees by (kind of day, hour), 1 on the average hour of a trading day. F: fees of the pools of one kind,
    hours in columns."""
    mean = F.mean(1) if F.size else np.zeros(0)
    use = mean > MIN_USD
    if use.sum() < 5 or F.shape[1] < 10 * 24:
        return np.ones((2, 24))
    rel, w = np.minimum(F[use] / mean[use, None], CAP), np.sqrt(mean[use])
    line = (rel * w[:, None]).sum(0) / w.sum()
    out = np.ones((2, 24))
    for k in (0, 1):
        on = closed == k
        if on.sum() < 24:
            out[k] = np.nan
            continue
        day = line[on].mean()
        for h in range(24):
            x = line[on & (hour == h)]
            out[k, h] = (x.sum() + SHRINK_DAYS * day) / (len(x) + SHRINK_DAYS)
    out[1] = np.where(np.isnan(out[1]), out[0], out[1])
    return out / out[0].mean()


def curves(F, stock, t0, ahead):
    """(pools of stocks, the others) as two rows of relative fees for every hour of the history plus `ahead`."""
    n = F.shape[1]
    closed, hour = slots(t0, n + ahead)
    rows, tables = [], []
    for sel in (stock, ~stock):
        t = profile(F[sel], closed[:n], hour[:n])
        tables.append(t)
        rows.append(t[closed, hour])
    return np.stack(rows), tables
