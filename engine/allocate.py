"""The split of a position that should earn most, within the limits. The page has the same code in JavaScript
(site/index.html, «allocate»): tests/parity.py checks that the two give the same answer.

A pool that will pay `pay` to all its voters gives a position with x votes in it pay * x / (others + x): every vote
added earns less than the one before. So the best split is the one where the last vote earns the same in every pool
that is used. With P the sum of the pays of the pools used, O of the others' votes and Q of sqrt(pay * others):

    x = sqrt(pay * others) * (size + O) / Q - others        earned in all = P - Q^2 / (size + O)

The second formula prices any set of pools at once, so the best set of at most `pools` is built one pool at a time,
each time the one that adds most, and then every pool is tried against every other one that is out.

Limits: at most `pools` pools and 20 per network (the contract's limit), each between `least` and `most` of the
position, and a network joins only if it adds more than `net_cost` dollars. Shares are whole percent.

And no two pools of a kind (apart): the pools of one token are paid well all together, and then badly all together.
Few pools, or many that move as one, are how a split ends far below the average vote.
"""
import numpy as np

PER_NET = 20
SEEN = 150              # pools considered: the ones a tenth of the position would earn most in
POOLS, MOST = 10, 0.2   # what the page starts from
KIN = {"*": 3}          # pools that hold stocks («*»): three at most. Of any other kind, one


def earned(pay, others, x):
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(x > 0, pay * x / (others + x), 0.0)


def fill(p, o, size, top=None):
    """Votes per pool for a set of pools, at most `top` in each (when they are enough to hold everything)."""
    n = len(p)
    x = np.zeros(n)
    if not n or size <= 0:
        return x
    if top is None or top >= size:
        top = np.inf
    elif top * n <= size:
        return np.full(n, size / n)
    q, free, left = np.sqrt(p * o), np.ones(n, dtype=bool), float(size)
    rank = np.argsort(-p / o, kind="stable")
    while True:
        # the pools paid best per vote come first: the last one worth using closes the set
        i = rank[free[rank]]
        root = np.cumsum(q[i]) / (left + np.cumsum(o[i]))          # square root of what the last vote earns
        used = i[:max(1, int((np.sqrt(p[i] / o[i]) > root).sum()))]
        r = q[used].sum() / (left + o[used].sum())
        x[free] = 0.0
        x[used] = np.maximum(q[used] / r - o[used], 0.0)
        over = free & (x > top * (1 + 1e-12))
        if not over.any():
            return x
        x[over] = top
        free &= ~over
        left -= top * over.sum()
        if left <= 0 or not free.any():
            return x


def best_set(p, o, size, pools, top=None):
    """Indexes of at most `pools` pools and what they earn together. The limit per pool only matters when the best
    split without it goes over: then the search goes on from there."""
    s, value = _search(p, o, size, pools, None, [])
    if top is None or top >= size or fill(p[s], o[s], size).max() <= top * (1 + 1e-9):
        return s, value
    return _search(p, o, size, max(pools, int(np.ceil(size / top - 1e-9))), top, s)


def _search(p, o, size, pools, top, s):
    n, cap = len(p), np.inf if top is None else top
    q, per = np.sqrt(p * o), np.sqrt(p / o)
    P1, O1, Q1, R1 = p.tolist(), o.tolist(), q.tolist(), per.tolist()

    def pour(s):
        """fill() for a handful of pools, which numbers one by one do sooner: (the pools at the limit, the ones under it
        that have votes, what the last vote of these earns, squared root, what they all earn)."""
        if cap * len(s) <= size:
            return list(s), [], 0.0, sum(P1[j] * (size / len(s)) / (O1[j] + size / len(s)) for j in s)
        full, left, made = [], size, 0.0
        while True:
            use = [j for j in s if j not in full]
            while True:
                P = Q = O = 0.0
                for j in use:
                    P, Q, O = P + P1[j], Q + Q1[j], O + O1[j]
                root = Q / (left + O)
                out = [j for j in use if R1[j] <= root]
                if not out:
                    break
                use = [j for j in use if R1[j] > root]
            over = [j for j in use if Q1[j] / root - O1[j] > cap * (1 + 1e-12)]
            if not over:
                return full, use, root, made + P - Q * Q / (left + O)
            full += over
            left -= cap * len(over)
            made += sum(P1[j] * cap / (O1[j] + cap) for j in over)
            if left <= 0 or len(full) == len(s):
                return full, [], 0.0, made

    def votes(s):
        full, use, root, _ = pour(s)
        top = max(cap, size / len(s))               # too few pools to hold everything share it alike
        return [top if j in full else Q1[j] / root - O1[j] if j in use else 0.0 for j in s]

    def worth(s):
        return pour(s)[3]

    def best_add(s, floor=-np.inf):
        """(what the set earns with the best other pool added, that pool). Under `floor` it does not matter which."""
        P, Q, O = p[s].sum() + p, q[s].sum() + q, o[s].sum() + o
        if top is None:
            # exact: the pools that would lose all of their votes leave the formula, the worst paid first
            root = Q / (size + O)
            for w in sorted(s, key=lambda i: (per[i], i)):
                gone = per[w] <= root
                if not gone.any():
                    break
                P, Q, O = P - p[w] * gone, Q - q[w] * gone, O - o[w] * gone
                root = Q / (size + O)
            v = np.where(per > root, P - Q * Q / (size + O), -np.inf)
            v[s] = -np.inf
            j = int(np.argmax(v))
            return float(v[j]), j
        # with a limit per pool: a vote taken from the set costs at least what its last vote earns (L), so pool j can
        # add at most (sqrt(p) - sqrt(L o))^2; the ones that promise more are priced one by one
        if len(s) * top >= size * (1 - 1e-9):
            full, use, root, now = pour(s)
            edge = root if use else min(Q1[i] / (O1[i] + top) for i in full)
            v = now + np.maximum(0.0, np.sqrt(p) - edge * np.sqrt(o)) ** 2
        else:
            v = P - Q * Q / (size + O)
        v[s] = -np.inf
        best, bj = floor, 0
        for j in np.argsort(-v, kind="stable"):
            if v[j] <= best:
                break
            w = worth(s + [int(j)])
            if w > best:
                best, bj = w, int(j)
        return best, bj
    s = list(s)
    value = worth(s) if s else 0.0
    while len(s) < min(pools, n):
        short = top is not None and len(s) * top < size * (1 - 1e-9)     # not enough pools yet to hold it all
        v, j = best_add(s, value * (1 + 1e-9) if s and not short else -np.inf)
        if s and not short and not v > value * (1 + 1e-9):
            break
        s.append(j)
        value = v
        if not short:
            s = [i for i, x in zip(s, votes(s)) if x > 0]
    for _ in range(200):
        best, move = value * (1 + 1e-6), None
        for a in range(len(s)):
            v, j = best_add(s[:a] + s[a + 1:], best)
            if v > best:
                best, move = v, (a, j)
        if move is None:
            break
        s[move[0]], value = move[1], best
    return s, value


def limited(p, o, net, size, pools, least=0.0, most=1.0):
    """best_set() with the other two limits: a pool under the smallest share leaves, and so does the least useful one
    of a network with more than 20."""
    top = size * most if most < 1 else None
    live = np.arange(len(p))
    while True:
        s, _ = best_set(p[live], o[live], size, pools, top)
        i = live[np.array(s, dtype=int)]
        x = fill(p[i], o[i], size, top)
        used = i[x > 0]
        xs = x[x > 0]
        out = None
        for c in np.unique(net[used]):
            here = np.flatnonzero(net[used] == c)
            if len(here) > PER_NET:
                out = used[here[np.argmin(earned(p[used[here]], o[used[here]], xs[here]))]]
        if out is None and len(used) > 1 and xs.min() < least * size - 1e-9:
            out = used[np.argmin(xs)]
        if out is None:
            y = np.zeros(len(p))
            y[used] = xs
            return y
        live = live[live != out]


def whole(p, o, size, x, most=1.0):
    """The split in whole percent: rounded down, then each point left goes where it earns most."""
    step = size / 100.0
    out = np.zeros(len(x), dtype=int)
    used = np.flatnonzero(x > 0)
    if not len(used):
        return out
    top = max(int(round(most * 100)), int(np.ceil(100 / len(used))))
    k = np.minimum(np.floor(x[used] / step + 1e-9).astype(int), top)
    pu, ou = p[used], o[used]
    while k.sum() < 100:
        gain = earned(pu, ou, (k + 1) * step) - earned(pu, ou, k * step)
        k[int(np.argmax(np.where(k < top, gain, -1.0)))] += 1
    out[used] = k
    return out


def apart(order, kin):
    """The pools of `order`, the best first, that a split may use together. kin: for every pool, the names of what it
    shares with others: its tokens (but not ether, bitcoin, dollars and euros, which price all the others), «*» for
    stocks. None: any."""
    if kin is None:
        return order
    seen, out = {}, []
    for i in order:
        if all(seen.get(k, 0) < KIN.get(k, 1) for k in kin[i]):
            out.append(i)
            for k in kin[i]:
                seen[k] = seen.get(k, 0) + 1
    return np.array(out, dtype=int)


def allocate(pay, others, net, size, allowed=None, pools=POOLS, least=0.01, most=MOST, net_cost=2.0, kin=None):
    """Whole percent for every pool (sum 100, or all zero when nothing can be voted)."""
    pay, others, net = np.asarray(pay, float), np.maximum(np.asarray(others, float), 1.0), np.asarray(net)
    result = np.zeros(len(pay), dtype=int)
    most = max(most, 1.0 / pools)               # few pools have to hold everything anyway
    live = pay > 0 if allowed is None else (pay > 0) & allowed
    i = np.flatnonzero(live)
    if not len(i) or size <= 0:
        return result
    i = i[np.argsort(-pay[i] / (others[i] + size / 10), kind="stable")]
    i = apart(i, kin)[:SEEN]
    p, o, c = pay[i], others[i], net[i]
    on, best, best_x = [], -np.inf, None
    nets = list(dict.fromkeys(c.tolist()))
    while len(on) < len(nets):
        # what each network could add at most, without the limits on shares: the hopeless ones are not worth solving
        bounds = []
        for n, a in enumerate(nets):
            if a not in on:
                j = np.flatnonzero(np.isin(c, on + [a]))
                bounds.append((best_set(p[j], o[j], size, pools)[1] - net_cost * len(on), n, a, j))
        value, found = -np.inf, None
        for bound, _, a, j in sorted(bounds, key=lambda t: (-t[0], t[1])):
            if bound <= max(value, best) + 1e-9:
                break
            x = np.zeros(len(i))
            x[j] = limited(p[j], o[j], c[j], size, pools, least, most)
            v = earned(p, o, x).sum() - net_cost * len(on)
            if v > value:
                value, found = v, (a, x)
        if found is None or (best_x is not None and value <= best + 1e-9):
            break
        best, best_x = value, found[1]
        on.append(found[0])
    result[i] = whole(p, o, size, best_x, most)
    return result
