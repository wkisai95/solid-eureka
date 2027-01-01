/* The liquidity section: node tests/lp.js
   From the receipts of an invented wallet the page's own code (the block «liquidity» of site/index.html) must find the
   positions, and its accounts must be the ones worked out here by hand: a position opened through the router and staked,
   then made larger; one opened and closed; a basic pool entered and left; LP that only passes through the router; someone
   else's positions moved in the same transaction. Then the text of a DeBank page, and that the two pages have the same block. */
const fs = require("fs"), path = require("path"), assert = require("assert");
const site = f => fs.readFileSync(path.join(__dirname, "..", "site", f), "utf8");
const START = "/* ==== liquidity ====", END = "/* ==== end liquidity ==== */", page = site("index.html"), mon = site("monitor.html");
const part = (s, a, b) => s.slice(s.indexOf(a), s.indexOf(b) + b.length);
const block = part(page, START, END);
assert.equal(part(mon, "  " + START, END).split("\n").map(l => l.replace(/^ {2}/, "")).join("\n"), block, "the two pages have a different block");
const LPX = new Function(block.slice(0, block.indexOf("\n})();\n") + 6) + "\nreturn LPX;")();

const w = x => BigInt.asUintN(256, BigInt(x)).toString(16).padStart(64, "0"), T = x => "0x" + w(x), TA = a => "0x" + a.slice(2).padStart(64, "0"), E18 = 10n ** 18n, DAY = 86400;
const at = c => "0x" + c.repeat(40), ME = at("1"), ROUTER = at("2"), NFPM = at("3"), POOL = at("4"), GAUGE = at("5"), BPOOL = at("6"), BGAUGE = at("7"), VAULT = at("8"), ZERO = at("0");
const S = { transfer: LPX.T.transfer, mint: LPX.T.mint, dep: LPX.T.dep, wd: LPX.T.wd, inc: "0x0f8712c47eb813e705bf827a60bdd551e6f2e055b4a1c2004304d52208a5a513", dec: "0x26f6a048ee9138f2c0ce266f322cb99228e8d619ae2bff30c67f8dcf9d2377b4",
  col: "0x40d0efd1a53d60ecbf40971b9daf7dc90178c3aadc7aab1765632738fa8b8f01", emc: "0x7b6bd720815adbeaaaed4fc759e1a535705901f33709fbb33e62ee9a89427bb1", ...Object.fromEntries(Object.entries(LPX.TB).map(([k, v]) => ["b" + k, v])) };
let n = 0;
const tx = (day, to, ...logs) => ({ x: "0x" + w(++n), b: 1000 + n, t: day * DAY, to, logs: logs.flat(1).map(([a, tp, d], i) => ({ a, tp, d: "0x" + (d || ""), i })) });
const made = (id, L, a0, a1, to) => [[NFPM, [S.transfer, T(0), TA(to), T(id)]], [POOL, [S.mint, TA(NFPM), T(-200), T(400)], w(0) + w(L) + w(a0) + w(a1)], [NFPM, [S.inc, T(id)], w(L) + w(a0) + w(a1) + w(-200) + w(400)]];
const stake = (id, L) => [[NFPM, [S.col, T(id)], w(0) + w(0) + w(0)], [NFPM, [S.transfer, TA(ROUTER), TA(GAUGE), T(id)]], [GAUGE, [S.dep, TA(ROUTER), TA(ME), T(id)], w(L)]];
const unstake = (id, L, em) => [[GAUGE, [S.emc, TA(ME), T(id), TA(ME)], w(em)], [NFPM, [S.transfer, TA(GAUGE), TA(ROUTER), T(id)]], [GAUGE, [S.wd, TA(ROUTER), TA(ME), T(id)], w(L)]];
const list = [
  tx(1, ROUTER, made(7, 900n, 100n * E18, 50n * 10n ** 6n, ROUTER), stake(7, 900n)),
  tx(2, ROUTER, [[BPOOL, [S.transfer, T(0), TA(ROUTER)], w(500)], [BPOOL, [S.bmint, TA(ROUTER), TA(ROUTER)], w(40n * E18) + w(20n * 10n ** 6n)], [BPOOL, [S.transfer, TA(ROUTER), TA(BGAUGE)], w(500)], [BGAUGE, [S.bdeposit, TA(ROUTER), TA(ME)], w(500)]]),
  tx(3, ROUTER, unstake(7, 900n, 8n * E18), [[POOL, [S.mint, TA(NFPM), T(-200), T(400)], w(0) + w(100) + w(10n * E18) + w(6n * 10n ** 6n)], [NFPM, [S.inc, T(7)], w(100) + w(10n * E18) + w(6n * 10n ** 6n) + w(-200) + w(400)]], stake(7, 1000n)),
  tx(4, ROUTER, made(8, 300n, 30n * E18, 15n * 10n ** 6n, ROUTER), stake(8, 300n)),
  tx(5, ROUTER, unstake(8, 300n, 2n * E18), [[NFPM, [S.dec, T(8)], w(300) + w(28n * E18) + w(16n * 10n ** 6n)], [NFPM, [S.col, T(8)], w(0) + w(29n * E18) + w(16n * 10n ** 6n)], [NFPM, [S.transfer, TA(ROUTER), T(0), T(8)]]]),
  tx(6, VAULT, [[NFPM, [S.dec, T(99)], w(5) + w(E18) + w(1)], [NFPM, [S.transfer, T(0), TA(VAULT), T(100)]], [NFPM, [S.inc, T(100)], w(5) + w(E18) + w(1) + w(0) + w(10)]]),
  tx(7, ROUTER, [[BGAUGE, [S.bwithdraw, TA(ROUTER), TA(ME)], w(200)], [BGAUGE, [S.bemc, TA(ME), TA(ME)], w(3n * E18)], [BPOOL, [S.transfer, TA(BGAUGE), TA(ROUTER)], w(200)], [BPOOL, [S.transfer, TA(ROUTER), TA(BPOOL)], w(200)], [BPOOL, [S.transfer, TA(BPOOL), T(0)], w(200)], [BPOOL, [S.bburn, TA(ROUTER), TA(ME)], w(17n * E18) + w(8n * 10n ** 6n)]]),
  tx(8, ROUTER, [[BGAUGE, [S.bwithdraw, TA(ROUTER), TA(ME)], w(300)], [BPOOL, [S.transfer, TA(BGAUGE), TA(ROUTER)], w(300)], [BPOOL, [S.transfer, TA(ROUTER), TA(ME)], w(300)]])      // from the gauge to the wallet
];
const P = { pool: POOL, gauge: GAUGE, nfpm: NFPM }, B = { pool: BPOOL, gauge: BGAUGE, basic: true };
const got = LPX.read(list, { a: ME, nfpms: new Set([NFPM]), cl: new Map([[GAUGE, P]]), bp: new Map([[BPOOL, B]]), bg: new Map([[BGAUGE, B]]), known: () => false });
assert.deepEqual(got.cl.map(p => [p.id, p.pool, p.tl, p.tu, p.ev.map(e => e.k).join(" ")]), [["7", POOL, -200, 400, "inc emc inc"], ["8", POOL, -200, 400, "inc emc dec col"]], "the positions found");
assert.deepEqual([...got.basic.keys()], [BPOOL]);
assert.deepEqual(got.basic.get(BPOOL).map(e => [e.k, e.L || e.ra, e.r0, e.r1]), [["lin", "500", String(40n * E18), "20000000"], ["lout", "200", String(17n * E18), "8000000"], ["emc", String(3n * E18), undefined, undefined]], "the basic pool");
assert.equal(LPX.liqOf(got.cl[0].ev), 1000n); assert.equal(LPX.liqOf(got.cl[1].ev), 0n); assert.equal(LPX.liqOf(got.basic.get(BPOOL)), 300n);

/* the accounts: token 0 is worth 1 $ on day 1 and a cent more every day, token 1 a dollar, AERO half a dollar */
const p0 = d => 1 + 0.01 * (d - 1), near = (a, b, m) => assert.ok(Math.abs(a - b) < 1e-9 * Math.max(1, Math.abs(b)), `${m}: ${a} instead of ${b}`);
const coins = (ev, id) => ev.map(e => { const q = { t: e.t, b: e.b, i: e.i, id }, d = e.t / DAY, a = { a0: Number(e.r0) / 1e18, a1: Number(e.r1) / 1e6, p0: p0(d), p1: 1 };
  return e.k === "emc" ? { ...q, k: "emc", amt: Number(e.ra) / 1e18, pa: 0.5 } : e.k === "lin" || e.k === "lout" ? { ...q, k: e.k === "lin" ? "inc" : "dec", direct: true, ...a } : { ...q, k: e.k, ...a }; });
const now = { p0: p0(9), p1: 1, pa: 0.5 };
const A = LPX.ledger(coins(got.cl[0].ev, "7"), { ...now, v0: 105, v1: 60, pend: 4 });
near(A.own, 100 * p0(1) + 50 + 10 * p0(3) + 6 - 4, "put in, without the 4 $ of rewards of the same transaction"); near(A.rei, 4, "rewards put back");
near(A.net, 105 * p0(9) + 60 - (100 * p0(1) + 50 + 10 * p0(3) + 6) + 4 + 2, "profit of the open position");
const C = LPX.ledger(coins(got.cl[1].ev, "8"), now);
near(C.net, 28 * p0(5) + 16 - (30 * p0(4) + 15) + 1 + 1 * p0(5), "profit of the closed position: what came out, its emissions, and the fee above what was withdrawn");
const D = LPX.ledger(coins(got.basic.get(BPOOL), "b"), { ...now, v0: 24, v1: 12 });
near(D.net, 24 * p0(9) + 12 + 17 * p0(7) + 8 - (40 * p0(2) + 20) + 1.5, "profit of the basic pool");

/* what is open now and what was closed before: a story is cut where nothing is left, and what is collected after belongs to
   the part that ended. Then the two parts of a pool, each on its own and together */
const ev = (b, k, L) => ({ b, i: 0, k, ...(L == null ? {} : k[0] === "l" ? { L: String(L) } : { l: String(L) }) }), cut = l => { const r = LPX.stretches(l); return [r.list.map(x => x.map(e => e.b).join(" ")).join(" | "), r.on]; };
assert.deepEqual(cut([ev(1, "inc", 100), ev(2, "emc"), ev(3, "dec", 100), ev(4, "col"), ev(5, "emc"), ev(6, "inc", 50), ev(7, "dec", 20)]), ["1 2 3 4 5 | 6 7", true], "closed and opened again");
assert.deepEqual(cut([ev(9, "fee"), ev(1, "lin", 10n ** 15n), ev(8, "lout", 10n ** 15n - 7n)]), ["1 8 9", false], "a few units left are nothing, and the order is the chain's");
assert.deepEqual(cut([ev(0, "emc"), ev(1, "lin", 5), ev(2, "lin", 5)]), ["0 1 2", true], "never empty");
const q = (k, d, a0, more) => ({ t: d * DAY, b: d, i: 0, id: "1", k, a0, a1: 0, p0: p0(d), p1: 1, ...more }), before = [q("inc", 1, 100), q("dec", 5, 90)], after = [q("inc", 6, 120, { id: "2" })], held = { ...now, v0: 130, v1: 0 };
const both = LPX.ledger([...before, ...after], held), shut = LPX.ledger(before, now), open = LPX.ledger(after, held);
near(open.own, 120 * p0(6), "the open part starts from its own deposit"); near(both.net, open.net + shut.net, "together they make what they make apart");
near(both.own, 100 * p0(1) + 120 * p0(6) - 90 * p0(5), "what went from one to the other was put in once");

/* the text of a DeBank page, a line for every cell or everything on tabs */
const bank = new Function("LS", part(page, "const bankUsd = ", "let BANK = ").replace(/let BANK = $/, "") + "\nreturn { bankRead, bankKey };")();
const TEXT = ["Portfolio", "$12,345", "+1.23%", "Base", "$10,000", "81%", "Wallet", "$1,500.12", "Token", "Price", "Amount", "USD Value", "AERO", "$0.4057", "1,234.5678", "$500.86", "WETH", "$3,012.11", "0.3318", "$999.26",
  "Aero", "$7,564.01", "Liquidity Pool", "Pool", "Balance", "Rewards", "USD Value", "AERO+WETH", "#123", "8,123.45 AERO", "1.0921 WETH", "12.34 AERO ($5.01)", "$6,590.33", "AERO+USDC(Bridged)", "1,200 AERO", "486.84 USDC", "0.0₅45 AERO (<$0.01)", "$973.68",
  "Staked", "Pool", "Balance", "USD Value", "AERO", "1,000 AERO", "$405.70", "1inch Network", "$33.10", "Yield", "Pool", "Balance", "USD Value", "1INCH", "100 1INCH", "$33.10",
  "Uniswap V3", "$1,202.41", "Liquidity Pool", "Pool", "Balance", "USD Value", "#77 USDC/WETH", "600 USDC", "0.2 WETH", "$1.2K", "ARB+USD₮0", "391.39 ARB", "0.01 USD₮0", "<$0.01"];
for (const sep of ["\n", "\t", "\r\n"]) assert.deepEqual(bank.bankRead(TEXT.join(sep)).map(r => [r.app, r.syms.join("/"), r.usd, r.rew]),
  [["Aero", "AERO/WETH", 6590.33, 5.01], ["Aero", "AERO/USDC(Bridged)", 973.68, 0.01], ["Uniswap V3", "USDC/WETH", 1200, 0]], "the pools of DeBank's text");
assert.equal(bank.bankKey(["AERO", "WETH"]), bank.bankKey(["ETH", "AERO"])); assert.equal(bank.bankKey(["USD₮0", "USDC(Bridged)"]), bank.bankKey(["USDC", "USDT"]));
assert.deepEqual(bank.bankRead("niente di tutto questo"), []);
console.log("the liquidity accounts are the ones worked out by hand, and the two pages have the same code");
