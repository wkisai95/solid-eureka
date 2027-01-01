"""The page's hour-by-hour earnings against the monitor's book: python tests/hours.py FOLDER

FOLDER holds the files of the data branch (positions.json, pos/, poolhist.json). For every position with at least
10,000 votes it runs the page's own code (hoursOf and inLast of site/index.html) with node, and compares what it finds
for the last 24 hours with what the monitor credited run by run, and the hours of the last full days with its days.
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
CODE
for (const f of fs.readdirSync(dir + '/pos')) {
  const s = JSON.parse(fs.readFileSync(dir + '/pos/' + f));
  for (const id of Object.keys(s.p)) {
    const rows = s.p[id], r = (s.r || {})[id], all = rows.reduce((t, c) => t + c[2], 0);
    if (all < 10000 || !r) continue;
    const wf = rows.reduce((t, c) => t + c[2] * (c[8] ?? 1), 0) / all, p = { r, born: r[0], aero: all };
    p.segs = segments(rows, (s.l || {})[id], s, wf); p.hours = hoursOf(p);
    const day = (r[6].find(d => d[0] === Math.floor(HIST.generated / 86400) * 86400 - 3 * 86400) || [0, 0]);
    out.push([+id, all, r[2], inLast(p, 24).usd, day[1], p.hours.filter(h => h.t >= day[0] && h.t < day[0] + 86400).reduce((t, h) => t + h.usd, 0)]);
  }
}
console.log(JSON.stringify(out));
"""


def main():
    html = (ROOT / "site" / "index.html").read_text()
    code = "\n".join(re.search(rf"^{h}.*?^}}\n", html, re.S | re.M).group(0) for h in
                     (r"function segments\(", r"function hoursOf\(", r"let MKT = null;\nfunction market\(", r"function inLast\("))
    code = "const yearly = (d, s, a) => d / s * YEAR / (a * D.aero_usd) * 100, aDay = () => null;\n" + code
    Path("/tmp/hours.js").write_text(RUN.replace("CODE", code))
    rows = json.loads(subprocess.run(["node", "/tmp/hours.js", sys.argv[1]], capture_output=True, text=True, check=True).stdout)
    for name, a, b in (("last 24 hours", 2, 3), ("three days ago", 4, 5)):
        err = sorted(abs(r[b] / r[a] - 1) for r in rows if r[a] > 0.5)
        tot = sum(r[b] for r in rows if r[a] > 0.5) / sum(r[a] for r in rows if r[a] > 0.5)
        print(f"{name}: {len(err)} positions, typical difference {err[len(err) // 2]:.1%}, 9 in 10 within "
              f"{err[int(len(err) * .9)]:.1%}, all together {tot - 1:+.2%}")
        if err[len(err) // 2] > 0.03:
            sys.exit(1)


if __name__ == "__main__":
    main()
