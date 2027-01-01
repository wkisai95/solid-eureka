"""The page and the engine split a position in the same way: python tests/parity.py [alloc.json]

Runs the page's own code (the «allocate» block of site/index.html) with node on random pools, and on the pools of an
alloc.json when given, and compares it with engine/allocate.py.
"""
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from engine import allocate as AL      # noqa: E402

RUN = """
const cases = JSON.parse(require('fs').readFileSync(0, 'utf8'));
console.log(JSON.stringify(cases.map(c => ALLOC.allocate(c.pay.map((p, i) => ({ pay: p, others: c.others[i], net: c.net[i], kin: c.kin && c.kin[i] })), c.size, c.o))));
"""


def page_code():
    html = (ROOT / "site" / "index.html").read_text()
    return re.search(r"/\* ==== allocate ====.*?/\* ==== end allocate ==== \*/", html, re.S).group(0)


def cases(path=None):
    rng = np.random.default_rng(7)
    out = []
    limits = [dict(pools=k) for k in (1, 2, 3, 5, 8, 10, 15, 20)] + [dict(pools=k, most=1.0) for k in (1, 3, 8, 20, 40)] + [
        dict(pools=10, least=.05), dict(pools=6, least=.12), dict(pools=10, most=.25), dict(pools=3, most=.2),
        dict(pools=8, most=.5, least=.03), dict(pools=10, net_cost=0.0), dict(pools=10, net_cost=8.0)]
    pools = []
    if path:
        d = json.loads(Path(path).read_text())
        p = [x for x in d["pools"] if not x.get("x")]
        pools += [([x["p"] * x.get("u", 1) for x in p], [max(1, x["v"]) for x in p], [x["c"] for x in p], kin)
                  for kin in (None, [x.get("g", []) for x in p])]
    for _ in range(25):
        n = int(rng.integers(1, 220))
        votes = np.exp(rng.normal(13, 2, n))
        pay = votes * 4e-4 * np.exp(rng.normal(0, .4, n))
        net = rng.choice(["a", "b", "c", "d"], n, p=[.7, .15, .1, .05]).tolist()
        # a token or two in four pools out of five, some of them in many; one pool in four holds stocks
        kin = [[f"T{t}" for t in set(rng.geometric(.07, rng.integers(0, 3)).tolist())] + ["*"] * int(rng.random() < .25)
               for _ in range(n)]
        pools += [(pay.tolist(), votes.tolist(), net, None), (pay.tolist(), votes.tolist(), net, kin)]
    for pay, votes, net, kin in pools:
        for lim in limits:
            out.append({"pay": pay, "others": votes, "net": net, "kin": kin,
                        "size": float(rng.choice([2e4, 381e3, 2e6])), "lim": lim})
    return out


def main():
    cs = cases(sys.argv[1] if len(sys.argv) > 1 else None)
    send = [{**{k: c[k] for k in ("pay", "others", "net", "kin", "size")},
             "o": {{"net_cost": "netCost"}.get(k, k): v for k, v in c["lim"].items()}} for c in cs]
    js = json.loads(subprocess.run(["node", "-e", page_code() + RUN], input=json.dumps(send), capture_output=True,
                                   text=True, check=True).stdout)
    same = worse = 0
    for c, j in zip(cs, js):
        p = AL.allocate(c["pay"], c["others"], c["net"], c["size"], kin=c["kin"], **c["lim"])
        held = Counter(k for i in np.flatnonzero(p) for k in (c["kin"] or [[]] * len(p))[i])
        assert all(n <= (3 if k == "*" else 1) for k, n in held.items()), held
        assert sum(j) == p.sum() == 100, (sum(j), p.sum(), c["lim"])
        same += list(p) == j
        pay, oth = np.array(c["pay"]), np.maximum(np.array(c["others"]), 1.0)
        e = lambda s: AL.earned(pay, oth, np.array(s) / 100 * c["size"]).sum()
        worse = max(worse, abs(e(j) / e(p) - 1))
    print(f"{len(cs)} cases, {same} identical, largest difference in what they earn {worse:.2e}")
    assert worse < 1e-6


if __name__ == "__main__":
    main()
