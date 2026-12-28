// One-off check, from a GitHub runner, of two ways the page could read the history of liquidity positions:
// Routescan's public Etherscan-style API (no key) and eth_getLogs on the public nodes (how wide a block range each
// accepts for one position manager and one event). Prints only shapes and counts.
const ORIGIN = "https://wkisai95.github.io";
const lp = await (await fetch("https://raw.githubusercontent.com/wkisai95/solid-eureka/data/lp.json")).json();
const INC = "0x3067048beee31b25b2f1681f88dac838c8bba36af25bfb2b7cf7473a5847e35f";
const out = (...a) => console.log(...a);
const timed = async (f, ms = 20000) => { const c = new AbortController(), t = setTimeout(() => c.abort(), ms); try { return await f(c.signal); } finally { clearTimeout(t); } };
async function head(cid) {
  for (const url of lp.chains[cid].rpcs) {
    try { const r = await timed(s => fetch(url, { method: "POST", signal: s, headers: { "Content-Type": "application/json" }, body: JSON.stringify({ jsonrpc: "2.0", id: 0, method: "eth_blockNumber", params: [] }) })); const j = await r.json(); if (j.result) return parseInt(j.result, 16); } catch (e) {}
  }
  return null;
}
const heads = {};
for (const cid of Object.keys(lp.chains)) heads[cid] = await head(cid);

out("== Routescan (Etherscan-style API, no key)");
for (const cid of Object.keys(lp.chains)) {
  const c = lp.chains[cid], latest = heads[cid];
  const u = `https://api.routescan.io/v2/network/mainnet/evm/${cid}/etherscan/api?module=logs&action=getLogs&fromBlock=${latest - 100000}&toBlock=latest&address=${c.nfpm[0]}&topic0=${INC}`;
  try {
    const r = await timed(s => fetch(u, { signal: s, headers: { Origin: ORIGIN } }));
    const t = await r.text();
    let shape;
    try { const j = JSON.parse(t); shape = `status=${j.status} message=${j.message} logs=${Array.isArray(j.result) ? j.result.length : String(j.result).slice(0, 60)}`; } catch (e) { shape = "not JSON"; }
    out(`${c.name}: ${r.status} allow-origin=${r.headers.get("access-control-allow-origin")} · ${shape}`);
  } catch (e) { out(`${c.name}: error ${e.message}`); }
  await new Promise(r => setTimeout(r, 700));
}

out("\n== eth_getLogs on the public nodes: the widest block range accepted for one position manager and one event");
for (const [cid, c] of Object.entries(lp.chains)) {
  const latest = heads[cid];
  for (const url of c.rpcs) {
    const res = [];
    for (const span of [10000, 100000, 1000000, 10000000]) {
      try {
        const r = await timed(s => fetch(url, { method: "POST", signal: s, headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ jsonrpc: "2.0", id: 0, method: "eth_getLogs", params: [{ address: c.nfpm[0], topics: [INC], fromBlock: "0x" + Math.max(0, latest - span).toString(16), toBlock: "0x" + latest.toString(16) }] }) }), 30000);
        const j = await r.json().catch(() => null);
        res.push(j && Array.isArray(j.result) ? `${span}:${j.result.length}` : `${span}:✗ ${String(j && j.error && j.error.message || r.status).slice(0, 60)}`);
        if (!(j && Array.isArray(j.result))) break;
      } catch (e) { res.push(`${span}:✗ ${e.name}`); break; }
    }
    out(`${c.name} ${new URL(url).host}: ${res.join(" · ")}`);
  }
}
