"""The shares of pools chosen by hand (ALLOC.deal of site/index.html) are the best there are: python tests/deal.py

Compares them, on random markets, with every possible split in whole percent of two and three pools, with and without
a share fixed by hand, and with the split the page advises when the pools are the same ones.
"""
import json
import re
import subprocess
from itertools import product
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
RUN = """
const cases = JSON.parse(require('fs').readFileSync(0, 'utf8'));
console.log(JSON.stringify(cases.map(c => {
  if (!c.all) return ALLOC.deal(c.p, c.o, c.size, c.fixed, c.lim);
  const x = ALLOC.allocate(c.p.map((p, i) => ({ pay: p, others: c.o[i], net: 'a' })), c.size, { pools: 8, ...c.lim }), i = x.map((_, j) => j).filter(j => x[j] > 0);
  return [i, i.map(j => x[j]), ALLOC.deal(i.map(j => c.p[j]), i.map(j => c.o[j]), c.size, i.map(() => null), c.lim)];
})));
"""


def worth(p, o, size, k):
    x = np.asarray(k) / 100 * size
    return float((p * x / (o + x)).sum())


def main():
    html = (ROOT / "site" / "index.html").read_text()
    code = re.search(r"/\* ==== allocate ====.*?/\* ==== end allocate ==== \*/", html, re.S).group(0)
    rng, cases = np.random.default_rng(3), []
    for n in range(400):
        m = 2 + n % 2
        o = np.exp(rng.normal(13, 2, m))
        fixed = [None] * m
        if n % 3 == 0:
            fixed[int(rng.integers(m))] = int(rng.integers(1, 90))
        cases.append(dict(p=(o * 4e-4 * np.exp(rng.normal(0, .5, m))).tolist(), o=o.tolist(), fixed=fixed,
                          size=float(rng.choice([2e4, 349e3, 2e6])), lim=dict(least=float(rng.choice([.01, .1])), most=float(rng.choice([.4, .7, 1.0])))))
    for _ in range(60):
        o = np.exp(rng.normal(13, 2, 120))
        cases.append(dict(all=1, p=(o * 4e-4 * np.exp(rng.normal(0, .4, 120))).tolist(), o=o.tolist(), size=349e3, lim=dict(least=.01, most=.4)))
    got = json.loads(subprocess.run(["node", "-e", code + RUN], input=json.dumps(cases), capture_output=True, text=True, check=True).stdout)
    same = 0
    for c, k in zip(cases, got):
        p, o = np.array(c["p"]), np.array(c["o"])
        if c.get("all"):
            i, advised, mine = k
            assert sum(mine) == 100 and worth(p[i], o[i], c["size"], mine) >= worth(p[i], o[i], c["size"], advised) - 1e-9
            assert max(abs(a - b) for a, b in zip(mine, advised)) <= 1, (mine, advised)
            same += mine == advised
            continue
        assert sum(k) == 100 and all(f is None or f == v for f, v in zip(c["fixed"], k)), (c["fixed"], k)
        free = [j for j, f in enumerate(c["fixed"]) if f is None]
        left = 100 - sum(f or 0 for f in c["fixed"])
        low, top = min(round(c["lim"]["least"] * 100), left // len(free)), max(round(c["lim"]["most"] * 100), -(-left // len(free)))
        best = 0.0
        for v in product(range(low, top + 1), repeat=len(free) - 1):
            last = left - sum(v)
            if low <= last <= top:
                x = [f or 0 for f in c["fixed"]]
                for j, y in zip(free, (*v, last)):
                    x[j] = y
                best = max(best, worth(p, o, c["size"], x))
        assert worth(p, o, c["size"], k) >= best * (1 - 1e-9), (c, k, best)
    print(f"400 splits of two or three pools: the best of all the possible ones. 60 advised splits: {same} the same, the others within one point")


if __name__ == "__main__":
    main()
