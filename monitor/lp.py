"""What the page needs to follow someone's liquidity positions on Aero's concentrated pools (lp.json).

Public data only, the same for everybody: for every chain its position managers (the NFT contracts of the
positions), its public RPC endpoints, its explorer and the names price services give it; for every concentrated
pool with a gauge its tokens, their decimals and its price of now (sqrtPriceX96 and tick); every basic pool
(volatile or stable) with its gauge and tokens; the dollar price of the tokens; the most liquid AERO pool on Base,
whose candles give AERO's price at any past hour. The page finds the positions of an address on its own, from the
device: the address never reaches the monitor.
"""
from eth_abi import decode

from . import aero as A
from . import chain as C
from . import marketdata as MD

NFT = bytes.fromhex("47ccca02")        # nft(): the position manager of a CL gauge
SLOT0 = bytes.fromhex("3850c7bd")      # slot0(): sqrtPriceX96, tick, ...

# explorers with an Etherscan-style API (getLogs over any block range), where known
EXPLORERS = {
    8453: "https://base.blockscout.com/api",
    10: "https://optimism.blockscout.com/api",
    42161: "https://arbitrum.blockscout.com/api",
    1: "https://eth.blockscout.com/api",
    57073: "https://explorer.inkonchain.com/api",
    4663: "https://robinhoodchain.blockscout.com/api",
    5042: "https://arcscan.app/api",
}
# the widest eth_getLogs block range the chain's public nodes accept (measured 28/12/2026): where the history of a
# position would take too many requests, the page does not try the nodes at all
LOG_SPAN = {8453: 50_000, 10: 10_000, 1: 10_000, 42161: 10_000_000, 57073: 10_000, 4663: 1_000_000, 5042: 100_000,
            99901: 10_000_000}
# DefiLlama's names of the chains, for dollar prices at a past time when GeckoTerminal has none
LLAMA = {8453: "base", 10: "optimism", 42161: "arbitrum", 1: "ethereum", 57073: "ink", 4663: "robinhood",
         5042: "arc", 99901: "elysium"}


def cl_gauges(state, cid):
    """(gauge, record) of the concentrated pools of a chain."""
    pre = f"{cid}:"
    out = []
    for k, g in (state.get("gauges") or {}).items():
        if k.startswith(pre) and isinstance(g, dict) and str(g.get("kind") or "").startswith("CL") and g.get("pool"):
            out.append((k.split(":", 1)[1].lower(), g))
    return out


def read_chain(rpc, cid, cs, state, log):
    """In the chain's worker: the position manager of every gauge (once) and the price of every concentrated pool."""
    gauges = cl_gauges(state, cid)
    if not gauges:
        return
    cs.pop("nfpm", None)
    known = cs.setdefault("nfpm_of", {})
    miss = [g for g, _ in gauges if g not in known]
    if miss:
        found = set()
        for g, (ok, data) in zip(miss, rpc.multicall([(g, NFT) for g in miss])):
            if ok and len(data) >= 32:
                known[g] = "0x" + data[12:32].hex()
                found.add(known[g])
        if found:
            log(f"{C.chain_short(cid)}: position manager {', '.join(sorted(found))} ({len(miss)} gauges read)")
    pools = sorted({g["pool"].lower() for _, g in gauges})
    px = {}
    for p, (ok, data) in zip(pools, rpc.multicall([(p, SLOT0) for p in pools])):
        if ok and len(data) >= 64:
            sp, tick = decode(["uint160", "int24"], data[:64])
            if sp:
                px[p] = [str(sp), int(tick)]
    cs["lp_px"] = px


def basic_gauges(state, cid):
    """(gauge, record) of the basic pools (volatile and stable) of a chain."""
    pre = f"{cid}:"
    return [(k.split(":", 1)[1].lower(), g) for k, g in (state.get("gauges") or {}).items()
            if k.startswith(pre) and isinstance(g, dict) and g.get("kind") in ("volatile", "stable") and g.get("pool")]


def _aero_pool(state, aero):
    """The Base pool with AERO and the most liquidity (DexScreener's figure), for AERO's past prices."""
    mk = (state.get("market") or {}).get("pools") or {}
    best = None
    for gauge, g in cl_gauges(state, C.BASE_CHAIN):
        if aero in ((g.get("t0") or "").lower(), (g.get("t1") or "").lower()):
            m = mk.get(A.gkey(C.BASE_CHAIN, gauge)) or mk.get(f"{C.BASE_CHAIN}:{gauge}") or []
            liq = m[3] if len(m) > 3 and m[3] else 0
            if best is None or liq > best[0]:
                best = (liq, g["pool"].lower())
    return best[1] if best else None


def _check(state, log):
    """Base WETH/USDC from its own slot0 against the market price: shows the decoding is right."""
    cs = (state.get("chains") or {}).get(str(C.BASE_CHAIN)) or {}
    px = (cs.get("lp_px") or {}).get("0x4a7af46bc8abc00048c6c7920a1488daf568366c")
    eth = (state.get("prices") or {}).get(A.tkey(C.BASE_CHAIN, "0x4200000000000000000000000000000000000006"))
    if px and eth:
        sp = int(px[0]) / 2 ** 96
        log(f"lp: Base WETH/USDC from slot0 ${sp * sp * 1e12:,.2f}, market ${eth[0]:,.2f}")


def export(state, cfg, now, aero, aero_usd, log):
    erc = state.get("erc20") or {}
    prices = state.get("prices") or {}
    aero = (aero or "").lower()
    chains, pools, basic, toks = {}, [], [], {A.tkey(C.BASE_CHAIN, aero)}
    for cid_s, cs in (state.get("chains") or {}).items():
        cid = int(cid_s)
        ccfg = (cfg.get("chains") or {}).get(cid_s) or {}
        anchors = cs.get("anchors") or []
        nf = cs.get("nfpm_of") or {}
        nfpms = sorted(set(nf.values()))
        chains[cid_s] = {"name": C.chain_short(cid), "nfpm": nfpms, "rpcs": list(ccfg.get("rpc") or [])[:6],
                         "explorer": EXPLORERS.get(cid), "llama": LLAMA.get(cid), "gt": MD.GT_NETWORKS.get(cid),
                         "logspan": LOG_SPAN.get(cid),
                         "from": C.START_BLOCK if cid == C.BASE_CHAIN else (anchors[0][0] if anchors else 0)}
        px = cs.get("lp_px") or {}
        for gauge, g in cl_gauges(state, cid):
            p = g["pool"].lower()
            t0, t1 = (g.get("t0") or "").lower(), (g.get("t1") or "").lower()
            e0, e1 = erc.get(A.tkey(cid, t0)) or {}, erc.get(A.tkey(cid, t1)) or {}
            sp = px.get(p) or [None, None]
            pools.append([cid, gauge, p, int(str(g["kind"])[2:] or 0), t0, t1, e0.get("dec", 18), e1.get("dec", 18),
                          e0.get("sym", "?"), e1.get("sym", "?"), sp[0], sp[1],
                          nfpms.index(nf[gauge]) if gauge in nf else -1])
            toks.add(A.tkey(cid, t0))
            toks.add(A.tkey(cid, t1))
        for gauge, g in basic_gauges(state, cid):
            t0, t1 = (g.get("t0") or "").lower(), (g.get("t1") or "").lower()
            e0, e1 = erc.get(A.tkey(cid, t0)) or {}, erc.get(A.tkey(cid, t1)) or {}
            basic.append([cid, gauge, g["pool"].lower(), 1 if g["kind"] == "stable" else 0, t0, t1, e0.get("dec", 18),
                          e1.get("dec", 18), e0.get("sym", "?"), e1.get("sym", "?")])
            toks.add(A.tkey(cid, t0))
            toks.add(A.tkey(cid, t1))
    _check(state, log)
    return {
        "generated": now,
        "aero": {"token": aero, "usd": aero_usd, "pool": _aero_pool(state, aero), "llama": f"base:{aero}"},
        "chains": chains,
        # chain, gauge, pool, tick spacing, token0, token1, decimals0, decimals1, symbol0, symbol1, sqrtPriceX96, tick,
        # index of the pool's position manager in chains[chain].nfpm (-1: not read yet)
        "pools": pools,
        # chain, gauge, pool, stable (1) or volatile (0), token0, token1, decimals0, decimals1, symbol0, symbol1
        "basic": basic,
        "prices": {k: prices[k][0] for k in sorted(toks) if k in prices and prices[k] and prices[k][0]},
    }
