"""Bluechip pools: both tokens are ETH (or one of its main staking versions), BTC (one of its main wrappers) or a major
dollar or euro stablecoin. The radar's option «Solo pool bluechip» allocates only on them, for periods of low volume.
On the history of 2/11-27/12/2026 (day by day, 381,000 votes, the radar's greedy split with 48 hours' fees capped at
the 7-day average; low volume: the market's last 48 hours under 80% of its 7-day average, 10 days) they followed the
estimate much better (95% of it made on the days of low volume, against 83% for every pool) but made 13% less in
total on those days (better on 4 of 10), 7% less on the others; +9% on 25-27/12.
Their fees do not fall less than the others': on the 13 days under 80% of the previous 7 days' average they fell 37%
from that average, the other pools' 32%.

Recognised by symbol and confirmed by price, so a token that only borrows a famous name is not one: a dollar
stablecoin must be worth $0.97-1.03, a euro one $1.00-1.35, an ETH version 0.97-1.35 ETH, a BTC wrapper 0.95-1.05 BTC
(ETH and BTC: the monitor's prices of WETH and cbBTC on Base). AERO is not one: it is the system's own token.
"""
from . import aero as A
from . import chain as C

USD = {"USDC", "USDBC", "USDC.E", "USDT", "USDT0", "DAI", "USDS", "USDE", "GHO", "PYUSD", "FRXUSD", "CRVUSD",
       "RLUSD", "USDG", "LUSD"}
EUR = {"EURC", "EURE"}
ETH = {"WETH", "ETH", "WSTETH", "STETH", "CBETH", "RETH", "WEETH"}
BTC = {"WBTC", "CBBTC", "TBTC", "LBTC", "BTCB"}
WETH_BASE = "0x4200000000000000000000000000000000000006"
CBBTC_BASE = "0xcbb7c0000ab88b473b1f5afd9ef808440eed33bf"


def _price_map(state, prices=None, max_age=7 * 86400):
    """Every token's latest price: this run's (a run prices only the tokens it needs), else the state's cache when it
    is at most a week older than the newest cached price."""
    cached = state.get("prices") or {}
    newest = max((v[1] for v in cached.values() if v and len(v) > 1 and v[1]), default=0)
    px = {k: v[0] for k, v in cached.items()
          if v and v[0] and (len(v) < 2 or not v[1] or newest - v[1] <= max_age)}
    px.update({k: v for k, v in (prices or {}).items() if v})
    return px


def family(sym, price, eth, btc):
    """'usd', 'eur', 'eth', 'btc' or None."""
    s = (sym or "").strip().upper().replace("₮", "T")
    if not price or price <= 0:
        return None
    if s in USD and 0.97 <= price <= 1.03:
        return "usd"
    if s in EUR and 1.0 <= price <= 1.35:
        return "eur"
    if s in ETH and eth and 0.97 <= price / eth <= 1.35:
        return "eth"
    if s in BTC and btc and 0.95 <= price / btc <= 1.05:
        return "btc"
    return None


def blue_keys(state, prices=None):
    """The gauges of the bluechip pools, on every chain."""
    px = _price_map(state, prices)
    eth, btc = px.get(A.tkey(C.BASE_CHAIN, WETH_BASE)), px.get(A.tkey(C.BASE_CHAIN, CBBTC_BASE))
    erc = state.get("erc20") or {}
    out = set()
    for k, g in (state.get("gauges") or {}).items():
        if not isinstance(g, dict) or not g.get("t0") or not g.get("t1"):
            continue
        cid = A.chain_of(k)
        ok = True
        for t in (g["t0"].lower(), g["t1"].lower()):
            tk = A.tkey(cid, t)
            if not family((erc.get(tk) or {}).get("sym"), px.get(tk), eth, btc):
                ok = False
                break
        if ok:
            out.add(k)
    return out
