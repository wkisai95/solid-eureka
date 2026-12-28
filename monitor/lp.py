"""What the page needs to follow someone's liquidity positions on Aero's concentrated pools (lp.json).

Public data only, the same for everybody: for every chain the position manager (the NFT contract of the
positions), its public RPC endpoints and its explorer; for every concentrated pool with a gauge its tokens, their
decimals and its price of now (sqrtPriceX96 and tick); the dollar price of the tokens. The page finds the positions
of an address on its own, from the device, and the address never reaches the monitor.
"""
from eth_abi import decode

from . import aero as A
from . import chain as C

NFT = "0x47ccca02"            # nft(): the position manager of a CL gauge
SLOT0 = "0x3850c7bd"          # slot0(): sqrtPriceX96, tick, ...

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
# DefiLlama's names of the chains, for dollar prices at a past time
LLAMA = {8453: "base", 10: "optimism", 42161: "arbitrum", 1: "ethereum", 57073: "ink", 4663: "robinhood",
         5042: "arc", 99901: "elysium"}


def cl_gauges(state, cid):
    """(gauge, record) of the concentrated pools of a chain."""
    pre = f"{cid}:"
    out = []
    for k, g in (state.get("gauges") or {}).items():
        if k.startswith(pre) and isinstance(g, dict) and str(g.get("kind") or "").startswith("CL") and g.get("pool"):
            out.append((k.split(":", 1)[1], g))
    return out


def read_chain(rpc, cid, cs, state, log):
    """In the chain's worker: the position manager (once) and the price of every concentrated pool (each run)."""
    gauges = cl_gauges(state, cid)
    if not gauges:
        return
    if not cs.get("nfpm"):
        res = rpc.multicall([(g, bytes.fromhex(NFT[2:])) for g, _ in gauges[:3]])
        for ok, data in res:
            if ok and len(data) >= 32:
                cs["nfpm"] = "0x" + data[12:32].hex()
                log(f"{C.chain_short(cid)}: position manager {cs['nfpm']}")
                break
    pools = sorted({g["pool"].lower() for _, g in gauges})
    res = rpc.multicall([(p, bytes.fromhex(SLOT0[2:])) for p in pools])
    px = {}
    for p, (ok, data) in zip(pools, res):
        if ok and len(data) >= 64:
            sp, tick = decode(["uint160", "int24"], data[:64])
            if sp:
                px[p] = [str(sp), int(tick)]
    cs["lp_px"] = px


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
    chains, pools, toks = {}, [], set()
    for cid_s, cs in (state.get("chains") or {}).items():
        cid = int(cid_s)
        ccfg = (cfg.get("chains") or {}).get(cid_s) or {}
        anchors = cs.get("anchors") or []
        chains[cid_s] = {"name": C.chain_short(cid), "nfpm": cs.get("nfpm"), "rpcs": list(ccfg.get("rpc") or [])[:6],
                         "explorer": EXPLORERS.get(cid), "llama": LLAMA.get(cid),
                         "from": C.START_BLOCK if cid == C.BASE_CHAIN else (anchors[0][0] if anchors else 0)}
        px = cs.get("lp_px") or {}
        for gauge, g in cl_gauges(state, cid):
            p = g["pool"].lower()
            t0, t1 = (g.get("t0") or "").lower(), (g.get("t1") or "").lower()
            e0, e1 = erc.get(A.tkey(cid, t0)) or {}, erc.get(A.tkey(cid, t1)) or {}
            sp = px.get(p) or [None, None]
            pools.append([cid, gauge.lower(), p, int(str(g["kind"])[2:] or 0), t0, t1, e0.get("dec", 18), e1.get("dec", 18),
                          e0.get("sym", "?"), e1.get("sym", "?"), sp[0], sp[1]])
            toks.add(A.tkey(cid, t0))
            toks.add(A.tkey(cid, t1))
    _check(state, log)
    return {
        "generated": now,
        "aero": {"token": aero, "usd": aero_usd, "llama": f"base:{aero}"},
        "chains": chains,
        # chain, gauge, pool, tick spacing, token0, token1, decimals0, decimals1, symbol0, symbol1, sqrtPriceX96, tick
        "pools": pools,
        "prices": {k: prices[k][0] for k in sorted(toks) if k in prices and prices[k] and prices[k][0]},
    }
