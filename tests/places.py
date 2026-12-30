"""The places in the ranking (engine/stays.py) against the page's own APRs: python tests/places.py FOLDER

FOLDER holds the files of the data branch (positions.json, pos/, stays/, poolhist.json). With node and the page's own
code (hoursOf and inLast of site/index.html) it works out the APR the page shows, last 24 hours and last 7 days, for
every position of at least 10,000 votes, puts them in order and compares the places with the engine's.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUN = """
const fs = require('fs'), dir = process.argv[2], H = 3600, YEAR = 365 * 24 * H, D = { aero_usd: 1 };
const HIST = JSON.parse(fs.readFileSync(dir + '/poolhist.json')), out = [];
const yearly = (d, s, a) => d / s * YEAR / (a * D.aero_usd) * 100;
CODE
for (const f of fs.readdirSync(dir + '/stays')) {
  const s = JSON.parse(fs.readFileSync(dir + '/pos/' + f)), e = JSON.parse(fs.readFileSync(dir + '/stays/' + f));
  for (const id of Object.keys(s.p)) {
    const rows = s.p[id], r = (s.r || {})[id], all = rows.reduce((t, c) => t + c[2], 0);
    if (all < 10000 || !r || !e.k[id]) continue;
    const wf = rows.reduce((t, c) => t + c[2] * (c[8] ?? 1), 0) / all, p = { r, born: r[0], aero: all };
    p.segs = segments(rows, (s.l || {})[id], s, wf); p.hours = hoursOf(p);
    out.push([+id, inLast(p, 24).apr, inLast(p, 168).apr, ...e.k[id][0]]);
  }
}
console.log(JSON.stringify(out));
"""


def main():
    html = (ROOT / "site" / "index.html").read_text()
    code = "\n".join(re.search(rf"^{h}.*?^}}\n", html, re.S | re.M).group(0) for h in
                     (r"function segments\(", r"function hoursOf\(", r"let MKT = null;\nfunction market\(", r"function inLast\("))
    Path("/tmp/places.js").write_text(RUN.replace("CODE", code))
    rows = json.loads(subprocess.run(["node", "/tmp/places.js", sys.argv[1]], capture_output=True, text=True, check=True).stdout)
    for name, apr, place in (("last 24 hours", 1, 3), ("last 7 days", 2, 4)):
        own = [r for r in rows if r[place] is not None and r[apr] is not None]
        line = sorted((r[apr] for r in own), reverse=True)
        # the page's APR puts it between the places of who made a little more and a little less than it
        off, wrong = [], 0
        for r in own:
            best = next((i for i, v in enumerate(line) if v <= r[apr] * 1.01), len(line)) + 1
            worst = next((i for i, v in enumerate(line) if v < r[apr] * 0.99), len(line)) + 1
            wrong += not best - 15 <= r[place] <= worst + 15
            off.append(abs(r[place] - next(i for i, v in enumerate(line) if v <= r[apr] * 1.0001) - 1))
        off.sort()
        print(f"{name}: {len(own)} positions, places typically {off[len(off) // 2]} apart, 9 in 10 within {off[int(len(off) * .9)]}; "
              f"{wrong / len(own):.1%} are not where an APR 1% higher or lower would put them")
        if off[len(off) // 2] > 40 or wrong / len(own) > 0.25:
            sys.exit(1)


if __name__ == "__main__":
    main()
