// One-off check, from a GitHub runner, of every service the page's liquidity section calls from the browser:
// CORS answers to the page's origin, JSON-RPC batches, the explorers' getLogs filters, GeckoTerminal candles,
// DefiLlama prices. It works on public positions picked from recent chain activity and prints only shapes and counts.
const ORIGIN = "https://wkisai95.github.io";
const lp = await (await fetch("https://raw.githubusercontent.com/wkisai95/solid-eureka/data/lp.json")).json();
const T = {
  inc: "0x3067048beee31b25b2f1681f88dac838c8bba36af25bfb2b7cf7473a5847e35f",
  transfer: "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef",
  emc: "0x7b6bd720815adbeaaaed4fc759e1a535705901f33709fbb33e62ee9a89427bb1",
  mint: "0x7a53080ba414158be7ec69b987b5fb7d07dee101fe85488f0853ae16239d0bde",
};
const w = x => BigInt(x).toString(16).padStart(64, "0");
const wa = a => a.replace(/^0x/, "").toLowerCase().padStart(64, "0");
const out = (...a) => console.log(...a);
const timed = async (f, ms = 20000) => { const c = new AbortController(), t = setTimeout(() => c.abort(), ms); try { return await f(c.signal); } finally { clearTimeout(t); } };

out("== CORS and batches of the public nodes (preflight as a browser does for a JSON POST)");
for (const [cid, c] of Object.entries(lp.chains)) {
  for (const url of c.rpcs) {
    let pre = "?", acao = "?", batch = "?";
    try {
      const r = await timed(s => fetch(url, { method: "OPTIONS", signal: s, headers: { Origin: ORIGIN, "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type" } }));
      pre = `${r.status} allow-origin=${r.headers.get("access-control-allow-origin")} allow-headers=${r.headers.get("access-control-allow-headers")}`;
    } catch (e) { pre = "error " + e.message; }
    try {
      const r = await timed(s => fetch(url, { method: "POST", signal: s, headers: { Origin: ORIGIN, "Content-Type": "application/json" },
        body: JSON.stringify([{ jsonrpc: "2.0", id: 0, method: "eth_blockNumber", params: [] }, { jsonrpc: "2.0", id: 1, method: "eth_chainId", params: [] }]) }));
      acao = r.headers.get("access-control-allow-origin");
      const j = await r.json().catch(() => null);
      batch = Array.isArray(j) ? `batch ok (${j.length})` : "no batch: " + JSON.stringify(j).slice(0, 80);
      batch = `${r.status} ${batch}`;
    } catch (e) { batch = "error " + e.message; }
    out(`${c.name} ${new URL(url).host}: preflight ${pre} · post allow-origin=${acao} · ${batch}`);
  }
}

async function rpc(cid, body) {
  for (const url of lp.chains[cid].rpcs) {
    try {
      const r = await timed(s => fetch(url, { method: "POST", signal: s, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }));
      if (r.ok) return await r.json();
    } catch (e) {}
  }
  return null;
}
const call = async (cid, to, data, from) => { const j = await rpc(cid, { jsonrpc: "2.0", id: 0, method: "eth_call", params: [from ? { from, to, data } : { to, data }, "latest"] }); return j && (j.result || ("ERR " + ((j.error || {}).message || "?"))); };

out("\n== explorers");
async function ex(cid, q) {
  const base = lp.chains[cid].explorer;
  const r = await timed(s => fetch(base + "?" + new URLSearchParams(q), { signal: s, headers: { Origin: ORIGIN } }));
  const j = await r.json().catch(() => null);
  return { status: r.status, acao: r.headers.get("access-control-allow-origin"), j };
}
for (const [cid, c] of Object.entries(lp.chains)) {
  if (!c.explorer) { out(`${c.name}: no explorer`); continue; }
  try {
    const head = await rpc(cid, { jsonrpc: "2.0", id: 0, method: "eth_blockNumber", params: [] });
    const latest = parseInt(head.result, 16);
    const r = await ex(cid, { module: "logs", action: "getLogs", fromBlock: String(latest - 200000), toBlock: "latest", address: c.nfpm[0], topic0: T.inc });
    const res = r.j && r.j.result;
    out(`${c.name}: HTTP ${r.status} allow-origin=${r.acao} status=${r.j && r.j.status} message=${r.j && r.j.message} logs=${Array.isArray(res) ? res.length : typeof res}`);
    if (Array.isArray(res) && res.length) {
      const l = res[res.length - 1];
      out(`  fields: ${Object.keys(l).join(",")} · blockNumber=${String(l.blockNumber).slice(0, 4)}… timeStamp=${String(l.timeStamp).slice(0, 4)}… logIndex=${l.logIndex} topics=${l.topics.length}`);
      const id = l.topics[1];
      const a = await ex(cid, { module: "logs", action: "getLogs", fromBlock: "0", toBlock: "latest", address: c.nfpm[0], topic1: id });
      out(`  topic1 only (no topic0): status=${a.j && a.j.status} message=${a.j && a.j.message} logs=${Array.isArray(a.j && a.j.result) ? a.j.result.length : JSON.stringify(a.j).slice(0, 120)}`);
      const own = await call(cid, c.nfpm[0], "0x6352211e" + w(id));
      if (own && own.length === 66) {
        const owner = "0x" + own.slice(26);
        const b = await ex(cid, { module: "logs", action: "getLogs", fromBlock: "0", toBlock: "latest", address: c.nfpm[0], topic0: T.transfer, topic2: "0x" + wa(owner), topic0_2_opr: "and" });
        out(`  Transfer to the owner (topic0 and topic2): status=${b.j && b.j.status} logs=${Array.isArray(b.j && b.j.result) ? b.j.result.length : JSON.stringify(b.j).slice(0, 120)}`);
        const code = await rpc(cid, { jsonrpc: "2.0", id: 0, method: "eth_getCode", params: [owner, "latest"] });
        const isGauge = lp.pools.some(p => String(p[0]) === cid && p[1] === owner);
        if (!isGauge && code && code.result === "0x") {
          const col = await call(cid, c.nfpm[0], "0xfc6f7865" + w(id) + wa(owner) + w((1n << 128n) - 1n) + w((1n << 128n) - 1n), owner);
          out(`  static collect from the owner: ${String(col).slice(0, 10)}… length ${String(col).length}`);
        } else out(`  owner is ${isGauge ? "a gauge" : "a contract"}`);
      }
      const rc = await rpc(cid, { jsonrpc: "2.0", id: 0, method: "eth_getTransactionReceipt", params: [l.transactionHash] });
      const logs = (rc && rc.result && rc.result.logs) || [];
      const mint = logs.filter(x => x.topics[0] === T.mint && x.topics[1] && x.topics[1].endsWith(c.nfpm[0].slice(2)));
      out(`  receipt: ${logs.length} logs, pool Mint by the position manager: ${mint.length}, known pool: ${mint.some(m => lp.pools.some(p => p[2] === m.address.toLowerCase()))}`);
    }
  } catch (e) { out(`${c.name}: error ${e.message}`); }
}

out("\n== a gauge: emissions by position, earned() with an empty list");
{
  const cid = "8453", g = lp.pools.find(p => p[0] === 8453 && p[8] === "WETH" && p[9] === "USDC")[1];
  const head = await rpc(cid, { jsonrpc: "2.0", id: 0, method: "eth_blockNumber", params: [] });
  const latest = parseInt(head.result, 16);
  const r = await ex(cid, { module: "logs", action: "getLogs", fromBlock: String(latest - 400000), toBlock: "latest", address: g, topic0: T.emc });
  const res = (r.j && r.j.result) || [];
  out(`EmissionsClaimed on the WETH/USDC gauge: ${Array.isArray(res) ? res.length : res}`);
  if (Array.isArray(res) && res.length) {
    const l = res[res.length - 1], acct = "0x" + l.topics[1].slice(26), id = l.topics[2];
    const a = await ex(cid, { module: "logs", action: "getLogs", fromBlock: "0", toBlock: "latest", address: g, topic2: id });
    const kinds = {};
    for (const x of (a.j && a.j.result) || []) kinds[x.topics[0].slice(0, 10)] = (kinds[x.topics[0].slice(0, 10)] || 0) + 1;
    out(`  topic2 only: status=${a.j && a.j.status} kinds=${JSON.stringify(kinds)}`);
    const e0 = await call(cid, g, "0xd942be03" + wa(acct) + w(64) + w(0));
    const e1 = await call(cid, g, "0xd942be03" + wa(acct) + w(64) + w(1) + w(id));
    const df = await call(cid, g, "0xba135be9" + wa(acct));
    const sv = await call(cid, g, "0x4b937763" + wa(acct));
    const big = x => /^0x[0-9a-f]+$/.test(String(x)) ? BigInt(x.slice(0, 66)) : String(x).slice(0, 60);
    out(`  earned(acct, []) = ${big(e0)} · earned(acct, [id]) = ${big(e1)} · deferredEmissions = ${big(df)} · stakedValues length ${sv && sv.length > 130 ? Number(BigInt("0x" + sv.slice(66, 130))) : sv}`);
  }
}

out("\n== GeckoTerminal and DefiLlama");
{
  const A = lp.aero, before = Math.floor(Date.now() / 1000) - 20 * 86400;
  const r = await fetch(`https://api.geckoterminal.com/api/v2/networks/base/pools/${A.pool}/ohlcv/hour?aggregate=1&limit=1000&currency=usd&token=${A.token}&before_timestamp=${before}`, { headers: { Origin: ORIGIN, Accept: "application/json" } });
  const j = await r.json().catch(() => null), list = (((j || {}).data || {}).attributes || {}).ohlcv_list || [];
  out(`GeckoTerminal AERO: HTTP ${r.status} allow-origin=${r.headers.get("access-control-allow-origin")} candles=${list.length} first=${list[0] && list[0][0]} last=${list.length && list[list.length - 1][0]} before=${before} close=${list[0] && list[0][4]}`);
  const W = lp.pools.find(p => p[0] === 8453 && p[8] === "WETH" && p[9] === "USDC");
  const r2 = await fetch(`https://api.geckoterminal.com/api/v2/networks/base/pools/${W[2]}/ohlcv/hour?aggregate=1&limit=5&currency=usd&token=${W[5]}`, { headers: { Accept: "application/json" } });
  const j2 = await r2.json().catch(() => null), l2 = (((j2 || {}).data || {}).attributes || {}).ohlcv_list || [];
  out(`GeckoTerminal USDC in WETH/USDC: HTTP ${r2.status} close=${l2[0] && l2[0][4]}; WETH: see below`);
  const r3 = await fetch(`https://api.geckoterminal.com/api/v2/networks/base/pools/${W[2]}/ohlcv/hour?aggregate=1&limit=5&currency=usd&token=${W[4]}`, { headers: { Accept: "application/json" } });
  const j3 = await r3.json().catch(() => null), l3 = (((j3 || {}).data || {}).attributes || {}).ohlcv_list || [];
  out(`GeckoTerminal WETH in WETH/USDC: HTTP ${r3.status} close=${l3[0] && l3[0][4]}`);
  for (const [cid, c] of Object.entries(lp.chains)) {
    const p = lp.pools.find(x => String(x[0]) === cid);
    if (!p || !c.gt) continue;
    const r4 = await fetch(`https://api.geckoterminal.com/api/v2/networks/${c.gt}/pools/${p[2]}/ohlcv/hour?aggregate=1&limit=2&currency=usd&token=${p[4]}`, { headers: { Accept: "application/json" } });
    out(`  ${c.name} (${c.gt}): HTTP ${r4.status}`);
    await new Promise(r => setTimeout(r, 2200));
  }
  const coins = { [`base:${W[4]}`]: [before], [A.llama]: [before] };
  for (const [cid, c] of Object.entries(lp.chains)) { const p = lp.pools.find(x => String(x[0]) === cid); if (p && c.llama) coins[`${c.llama}:${p[4]}`] = [before]; }
  const r5 = await fetch("https://coins.llama.fi/batchHistorical?coins=" + encodeURIComponent(JSON.stringify(coins)) + "&searchWidth=6h", { headers: { Origin: ORIGIN } });
  const j5 = await r5.json().catch(() => null);
  out(`DefiLlama: HTTP ${r5.status} allow-origin=${r5.headers.get("access-control-allow-origin")} keys=${Object.keys((j5 || {}).coins || {}).length}/${Object.keys(coins).length}`);
  for (const [k, v] of Object.entries((j5 || {}).coins || {})) out(`  ${k.split(":")[0]}: ${(v.prices || []).length} prices, first ${JSON.stringify((v.prices || [])[0])}`);
}
