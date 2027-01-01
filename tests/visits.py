"""What the page says a position made in a pool, against the engine's: python tests/visits.py FOLDER

FOLDER holds the files of the data branch (positions.json, pos/, stays/, last/, poolhist.json). For every position with at least
10,000 votes, with node and the page's own code: every stay of the last week as the page works it out (staysOf), against
the engine's (stays/), and against what the page says that the same votes would have made there in the same hours
(wouldMake, the arithmetic of the APRs shown next to a pool about to be voted). Then what each of them earned in the last
12 hours, the page's hours against the ones a widget reads (last/).
"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUN = """
const fs = require('fs'), dir = process.argv[2], H = 3600, YEAR = 365 * 24 * H, D = { aero_usd: 1 }, out = [], last = [];
const HIST = JSON.parse(fs.readFileSync(dir + '/poolhist.json'));
let ME = null;
CODE
for (const f of fs.readdirSync(dir + '/stays')) {
  const s = JSON.parse(fs.readFileSync(dir + '/pos/' + f)), e = JSON.parse(fs.readFileSync(dir + '/stays/' + f));
  const l = JSON.parse(fs.readFileSync(dir + '/last/' + f));
  for (const id of Object.keys(e.p)) {
    const rows = s.p[id], r = (s.r || {})[id], all = (rows || []).reduce((t, c) => t + c[2], 0);
    if (all < 10000 || !r) continue;
    const p = { id, r, wf: rows.reduce((t, c) => t + c[2] * (c[8] ?? 1), 0) / all };
    p.segs = segments(rows, (s.l || {})[id], s, p.wf); p.hours = hoursOf(p);
    ME = { pos: [p] };
    const lately = (n, hours) => hours.reduce((t, [a, z, usd]) => t + usd * Math.max(0, z - Math.max(a, l.t - n * H)) / (z - a), 0);
    if (l.p[id]) last.push([+id, all, l.p[id][0], lately(12, p.hours.map(h => [h.t, h.end, h.usd])),
                            lately(12, l.p[id][2].map((usd, i, a) => { const t = l.h - (a.length - 1 - i) * H; return [t, Math.min(t + H, l.t), usd]; }))]);
    for (const x of staysOf(p, null)) {
      if (x.from < HIST.t0 || x.to - x.from < 6 * H) continue;
      const w = e.p[id].find(y => e.keys[y[0]] === x.k && y[1] === x.from);
      out.push([+id, x.k, x.usd, w ? w[4] : null, wouldMake(x.k, x.v * p.wf, x.from, x.to), p.wf]);
    }
  }
}
console.log(JSON.stringify([out, last]));
"""


def main():
    html = (ROOT / "site" / "index.html").read_text()
    code = "\n".join(re.search(rf"^{h}.*?^}}(?:;)?\n", html, re.S | re.M).group(0) for h in
                     (r"function segments\(", r"function hoursOf\(", r"function staysOf\(", r"function wouldMake\(", r"const mineIn = "))
    Path("/tmp/visits.js").write_text(RUN.replace("CODE", code))
    rows, last = json.loads(subprocess.run(["node", "/tmp/visits.js", sys.argv[1]], capture_output=True, text=True, check=True).stdout)
    print(f"{len(rows)} stays, {sum(r[3] is None for r in rows)} not in the engine's files")
    for name, i in (("the engine's", 3), ("«would have made»", 4)):
        pairs = [(r[i], r[2]) for r in rows if r[i] is not None and r[2] > 0.5]
        err = sorted(abs(a / b - 1) for a, b in pairs)
        print(f"{name}: typical difference {err[len(err) // 2]:.1%}, 9 in 10 within {err[int(len(err) * .9)]:.1%}, "
              f"all together {sum(a for a, _ in pairs) / sum(b for _, b in pairs) - 1:+.2%}")
        if err[len(err) // 2] > 0.03:
            sys.exit(1)
    off = sorted(abs(w / p - 1) for _, _, _, p, w in last if p > 0.5)
    wrong = [r for r in last if abs(r[2] - r[1]) > 2]
    print(f"last 12 hours of {len(last)} positions: typical difference {off[len(off) // 2]:.1%}, 9 in 10 within "
          f"{off[int(len(off) * .9)]:.1%}, all together {sum(r[4] for r in last) / sum(r[3] for r in last) - 1:+.2%}; "
          f"{len(wrong)} with another number of votes")
    if off[len(off) // 2] > 0.03 or wrong:
        sys.exit(1)


if __name__ == "__main__":
    main()
