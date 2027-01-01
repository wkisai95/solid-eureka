"""The places in the ranking (engine/stays.py) against the page's own accounts: python tests/places.py FOLDER

FOLDER holds the files of the data branch (positions.json, pos/, stays/, poolhist.json, alloc.json). With node and the
page's own code (hoursOf and inLast of site/index.html) it works out the APR the page shows, last 24 hours, 48 hours and
7 days, for every position of at least 10,000 votes, puts them in order and compares the places with the engine's, in the
ranking of the positions over 10,000 votes and in the one over 100,000. Then it does the same for the places of the
splits under check: how many of the big positions made more, per vote, from the moment of the forecast to now.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUN = """
const fs = require('fs'), dir = process.argv[2], H = 3600, YEAR = 365 * 24 * H, D = { aero_usd: 1 };
const HIST = JSON.parse(fs.readFileSync(dir + '/poolhist.json')), A = JSON.parse(fs.readFileSync(dir + '/alloc.json')), T = A.track, out = [], big = [];
const yearly = (d, s, a) => d / s * YEAR / (a * D.aero_usd) * 100, aDay = () => null;
CODE
let hours = null;
for (const f of fs.readdirSync(dir + '/stays')) {
  const s = JSON.parse(fs.readFileSync(dir + '/pos/' + f)), e = JSON.parse(fs.readFileSync(dir + '/stays/' + f));
  hours = e.rank.hours;
  for (const id of Object.keys(s.p)) {
    const rows = s.p[id], r = (s.r || {})[id], all = rows.reduce((t, c) => t + c[2], 0);
    if (all < 10000 || !r || !e.k[id]) continue;
    const wf = rows.reduce((t, c) => t + c[2] * (c[8] ?? 1), 0) / all, p = { r, wf, born: r[0], aero: all };
    p.segs = segments(rows, (s.l || {})[id], s, wf); p.hours = hoursOf(p);
    out.push([+id, all, ...hours.map(n => inLast(p, n).apr), ...e.k[id].flat()]);
    big.push(p);
  }
}
/* the splits under check, one every few hours: the place with 8 pools, and the one found here */
const i = T.ks.indexOf(8), checks = (T.now || []).filter(r => r[5] && r[1] >= 2).filter((r, j) => j % 29 === 0).map(([t, , , got, , at, of]) => {
  const now = HIST.generated, mine = got[i] / A.size / (now - t);
  let more = 0, all = 0;
  for (const p of big) {
    let usd = 0, held = 0, on = 0;
    for (const h of p.hours) usd += h.usd * Math.max(0, h.end - Math.max(h.t, t)) / (h.end - h.t);
    let end = t;                                     // a position can vote on more chains at the same time
    for (const s of p.segs) { const a = Math.max(s.from, t), b = Math.min(s.to, now); if (b <= a) continue; held += (b - a) * s.at.reduce((x, y) => x + y.v, 0) / (p.wf || 1); on += Math.max(0, b - Math.max(a, end)); end = Math.max(end, b); }
    const secs = now - Math.max(t, p.born);
    if (held / on < 100000 || on < (now - t) / 2 || secs < (now - t) / 2) continue;
    all++; more += usd / (held / on) / secs > mine;
  }
  return [(now - t) / H, at[i], of, more + 1, all];
});
console.log(JSON.stringify({ hours, rows: out, checks }));
"""


def main():
    html = (ROOT / "site" / "index.html").read_text()
    code = "\n".join(re.search(rf"^{h}.*?^}}\n", html, re.S | re.M).group(0) for h in
                     (r"function segments\(", r"function hoursOf\(", r"let MKT = null;\nfunction market\(", r"function inLast\("))
    Path("/tmp/places.js").write_text(RUN.replace("CODE", code))
    found = json.loads(subprocess.run(["node", "--max-old-space-size=4000", "/tmp/places.js", sys.argv[1]], capture_output=True, text=True, check=True).stdout)
    hours, rows, failed = found["hours"], found["rows"], False
    for g, least in enumerate((10_000, 100_000)):
        for w, n in enumerate(hours):
            apr, place = 2 + w, 2 + len(hours) * (1 + g) + w
            own = [r for r in rows if r[1] >= least and r[place] is not None and r[apr] is not None]
            line = sorted((r[apr] for r in own), reverse=True)
            # the page's APR puts it between the places of who made a little more and a little less than it
            off, wrong, slack = [], 0, max(4, len(own) // 260)
            for r in own:
                best = next((i for i, v in enumerate(line) if v <= r[apr] * 1.01), len(line)) + 1
                worst = next((i for i, v in enumerate(line) if v < r[apr] * 0.99), len(line)) + 1
                wrong += not best - slack <= r[place] <= worst + slack
                off.append(abs(r[place] - next(i for i, v in enumerate(line) if v <= r[apr] * 1.0001) - 1))
            off.sort()
            print(f"over {least:,} votes, last {n} hours: {len(own)} positions, places typically {off[len(off) // 2]} apart, 9 in 10 within "
                  f"{off[int(len(off) * .9)]}; {wrong / len(own):.1%} are not where an APR 1% higher or lower would put them")
            failed |= off[len(off) // 2] > len(own) / 90 or wrong / len(own) > 0.25
    for age, place, many, here, all_ in found["checks"]:
        print(f"split of {age:.1f} hours ago: {place} of {many} for the engine, {here} of {all_} here")
        failed |= abs(place / many - here / all_) > 0.03
    sys.exit(int(failed))


if __name__ == "__main__":
    main()
