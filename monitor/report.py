"""Builds the snapshot published for the page and used by the alert rules."""
import statistics

from . import aero as A
from . import big as BG
from . import bluechip as B
from . import chain as C
from . import earnings as E
from . import marketdata as MD

HOUR = 3600
DAY = 86400


def cooldown_end(t, cooldown):
    if not t.get("last"):
        return 0
    return int(t["last"] + cooldown - min(int(t.get("red", 0) or 0), cooldown))


def is_active(t):
    """Has moved at least once after its first allocation, so it is likely to move again."""
    return t.get("n", 0) >= 2 or (t.get("last", 0) - t.get("first", t.get("last", 0))) > HOUR


def _closest(series, ts, tol=3 * HOUR):
    best = None
    for p in series or []:
        if abs(p[0] - ts) <= tol and (best is None or abs(p[0] - ts) < abs(best[0] - ts)):
            best = p
    return best


def record_routing(state, routing, now):
    hour = now - now % HOUR
    hist = state["routing_hist"]
    for key, aggs in routing.items():
        for agg, sizes in aggs.items():
            for size, (sp, sa) in sizes.items():
                series = hist.setdefault(key, {}).setdefault(f"{agg}:{size}", [])
                if series and series[-1][0] == hour:
                    series[-1] = [hour, sp, sa]
                else:
                    series.append([hour, sp, sa])
                cutoff = now - 8 * 24 * HOUR
                hist[key][f"{agg}:{size}"] = [p for p in series if p[0] >= cutoff]


def _r4(x):
    return round(x, 4) if x is not None else None


def chain_cooldown(state, cid, default):
    return ((state["chains"].get(str(cid)) or {}).get("params") or {}).get("cooldown") or default


def positions(state, default_cooldown):
    """Every (chain, position) with an allocation: (cid, tid, token state, size, cooldown end, active)."""
    out = []
    for cid, cs in state["chains"].items():
        cd = chain_cooldown(state, cid, default_cooldown)
        for tid, t in cs.get("tokens", {}).items():
            size = sum(t["a"].values())
            if size <= 0:
                continue
            out.append((int(cid), tid, t, size, cooldown_end(t, cd), is_active(t)))
    return out


# the wrapped form of each chain's gas coin (None: the gas coin is USDC itself)
GAS_WRAPPED = {8453: "0x4200000000000000000000000000000000000006", 10: "0x4200000000000000000000000000000000000006",
               1: "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2", 42161: "0x82af49447d8a07e3bd95bd0d56f35241523fbab1",
               57073: "0x4200000000000000000000000000000000000006", 4663: "0x0bd7d308f8e1639fab988df18a8011f41eacad73",
               99901: "0xba876237b0f021a6c6d852d6c26e107997cc5e81", 5042: None}


def build(state, params, prices, now, cfg, routing_errors=None, status=None):
    cooldown = params["cooldown"]
    aero_usd = prices.get(A.tkey(C.BASE_CHAIN, params["aero"]))
    pos = positions(state, cooldown)

    # per-pool counters
    per_pool = {}
    for cid, tid, t, size, end, active in pos:
        for g, amt in t["a"].items():
            d = per_pool.setdefault(g, {"positions": 0, "nominal": 0.0, "free_now": 0.0, "free_6h": 0.0,
                                        "free_24h": 0.0, "free_now_active": 0.0, "free_6h_active": 0.0,
                                        "free_24h_active": 0.0, "free_3h_active": 0.0})
            d["positions"] += 1
            d["nominal"] += amt
            for label, horizon in (("free_now", 0), ("free_6h", 6), ("free_24h", 24)):
                if end <= now + horizon * HOUR:
                    d[label] += amt
                    if active:
                        d[label + "_active"] += amt
            if active and now < end <= now + cfg["thresholds"]["wave_window_h"] * HOUR:
                d["free_3h_active"] += amt

    # waves: sAERO whose cooldown ends in each of the next 48 hours, on every chain
    waves = [{"h": now - now % HOUR + i * HOUR, "active": 0.0, "all": 0.0} for i in range(49)]
    for cid, tid, t, size, end, active in pos:
        if now < end <= now + 48 * HOUR:
            i = (end - (now - now % HOUR)) // HOUR
            if 0 <= i < len(waves):
                waves[i]["all"] += size
                if active:
                    waves[i]["active"] += size

    # calendar of large positions
    min_size = cfg["thresholds"]["calendar_min_saero"]
    cal = []
    for cid, tid, t, size, end, active in pos:
        if size < min_size or end > now + 48 * HOUR:
            continue
        if end <= now and not active:
            continue
        top = sorted(t["a"].items(), key=lambda kv: -kv[1])[:3]
        cal.append({"id": int(tid), "chain": C.chain_short(cid), "saero": round(size), "ends": end,
                    "active": active, "free": end <= now, "moves": t.get("n", 0),
                    "pools": [[A.gauge_name(state, g), round(a)] for g, a in top]})
    cal.sort(key=lambda r: (r["ends"], -r["saero"]))

    # pools
    rows = []
    mkt = state.get("market") or {}
    mkt_pools = mkt.get("pools") or {}
    blue = B.blue_keys(state, prices)
    epv = BG.emissions_per_vote(state)
    prot = BG.protocol_votes(state)

    def pool_row(key, ap):
        m = state["gauges"].get(key) or {}
        cid = A.chain_of(key)
        fees48 = A.fees_usd(state, key, now - 48 * HOUR, now + HOUR)
        inc48 = A.incentive_usd(state, prices, key, now - 48 * HOUR, now)
        inc_next = A.incentive_usd(state, prices, key, now, now + 48 * HOUR)
        r = {"key": key, "name": A.gauge_name(state, key), "chain": C.chain_short(cid), "cid": cid,
             "kind": m.get("kind", "?"), "pool": m.get("pool"), "ap": round(ap)}
        if key in blue:
            r["blue"] = True        # both tokens ETH, BTC or a major stablecoin (bluechip.py)
        # hourly fees of the last day (index 0: the current hour) and the incentives streamed in it: the page's APR
        # over 6, 12, 18 and 24 hours and its warning when the fees come from a few hours
        hourly = A.fee_hours(state, key)
        h0 = now - now % HOUR
        fh = [round(hourly.get(h0 - i * HOUR, 0.0), 2) for i in range(25)]
        while fh and not fh[-1]:
            fh.pop()
        if fh:
            r["fh"] = fh
        inc24 = A.incentive_usd(state, prices, key, now - 24 * HOUR, now)
        if inc24 > 0:
            r["inc24h"] = round(inc24, 2)
        # hourly traded volume (DexScreener, one snapshot an hour; index 0: this hour) and fees per dollar traded:
        # fee transfers arrive in batches on some chains, the volume shows when the trading really happened
        vh, v48 = MD.hourly_volume(state, key, now)
        if vh and any(v for v in vh if v):
            r["vh"] = vh
        if v48 and fees48 > 0:
            r["fpv"] = round(min(0.01, fees48 / v48), 7)
        mv = mkt_pools.get(key)
        if mv:
            # this pool's volume and liquidity, and the same pair on every DEX of the chain
            r["vol24h"], r["liq"] = mv[2], mv[3]
            if mv[4]:
                r["pair_vol24h"] = mv[4]
                r["pair_share"] = round(min(1.0, mv[2] / mv[4]), 4)
        return m, r, fees48, inc48, inc_next

    for key, ap in sorted(state["ap"].items(), key=lambda kv: -kv[1])[:500]:
        m, r, fees48, inc48, inc_next = pool_row(key, ap)
        past = (state.get("ap_past") or {}).get(key) or {}
        rev48 = fees48 + inc48
        for h in (1, 6, 24, 48):
            v = past.get(h) if isinstance(past, dict) else None
            if v is None:
                v = past.get(str(h)) if isinstance(past, dict) else None
            r[f"d{h}h"] = round(ap - v) if v is not None else None
        pp = per_pool.get(key, {})
        r.update({k: round(v) for k, v in pp.items() if k != "positions"})
        r["positions"] = pp.get("positions", 0)
        r["fees48h"] = round(fees48, 2)
        dfee, prev48 = A.fee_change(state, key, now)
        if prev48 is not None:
            r["fees_prev48h"] = round(prev48, 2)      # the 48 hours before: the radar's fee trend and volume spikes
            r["dfee"] = dfee
        r["inc48h"] = round(inc48, 2)
        r["inc_next48h"] = round(inc_next, 2)
        r["rev48h"] = round(rev48, 2)
        week = A.fees_week(state, key, now)
        if week is not None:
            r["fees48_7d"] = round(week, 2)          # fees of the last 7 days per 48 hours: the radar's ceiling
        pk = A.fees_peak6(state, key, now)
        if pk is not None:
            r["fees_pk6"] = round(pk, 3)             # share of the 48 hours' fees in the best 6: the radar's discount
        if m.get("ok") is False:
            r["blocked"] = True
        if aero_usd and ap > 0:
            r["apr"] = round(rev48 / 2 * 365 / (ap * aero_usd) * 100, 2)
            r["apr_next"] = round((fees48 + inc_next) / 2 * 365 / (ap * aero_usd) * 100, 2)
            r["usd_day_1000"] = round(rev48 / 2 / (ap / 1000), 4)
        # what the pool gives its liquidity providers. Every vote sends the chain's emissions per vote to the gauge, up
        # to the cap an operator sets following the fees; the voters get the fees and incentives, the LPs the AERO.
        # em: AERO a day to the LPs; emf: their value per $ of fees (48 hours); capd: the votes ask for more than the
        # cap, so more votes add no AERO; prot: the protocol's relays' share of the votes
        e_vote = epv.get(int(r["cid"]))
        if e_vote and ap > 0:
            ask = ap * e_vote
            cap = m.get("cap")
            em = min(ask, cap) if cap is not None else ask
            r["em"] = round(em * DAY)
            if cap is not None and ask > cap:
                r["capd"] = True
            if aero_usd and fees48 >= 20:
                r["emf"] = round(em * DAY * aero_usd / (fees48 / 2), 2)
        if prot.get(key) and ap > 0:
            r["prot"] = round(min(1.0, prot[key] / ap), 3)
        hist = state["routing_hist"].get(key) or {}
        if hist:
            r["routing"] = {}
            for series_key, series in hist.items():
                last = series[-1]
                if now - last[0] > 3 * HOUR:
                    continue
                prev = _closest(series, last[0] - 24 * HOUR)
                r["routing"][series_key] = {"pool": last[1], "aero": last[2],
                                            "pool_24h": prev[1] if prev else None,
                                            "aero_24h": prev[2] if prev else None}
        spark = [state["ap_hist"][h].get(key) for h in sorted(state["ap_hist"])[-48:]]
        if any(v for v in spark):
            r["spark"] = [round(v) if v else 0 for v in spark]
        rows.append(r)
    # pools that earned revenue but have no allocation at all (the first allocator takes everything)
    for key in set(state["fees"]) | set(state.get("acc") or {}) | {p["g"] for p in state["incentives"].values()}:
        if key in state["ap"]:
            continue
        m, r, fees48, inc48, inc_next = pool_row(key, 0)
        if fees48 + inc_next < 1:
            continue
        r.update({"fees48h": round(fees48, 2), "inc48h": round(inc48, 2), "inc_next48h": round(inc_next, 2),
                  "rev48h": round(fees48 + inc48, 2), "positions": 0, "unallocated": True})
        week = A.fees_week(state, key, now)
        if week is not None:
            r["fees48_7d"] = round(week, 2)
        dfee, prev48 = A.fee_change(state, key, now)
        if prev48 is not None:
            r["fees_prev48h"] = round(prev48, 2)
            r["dfee"] = dfee
        if m.get("ok") is False:
            r["blocked"] = True
        rows.append(r)

    # chains
    chains = []
    for cid_s, cs in sorted(state["chains"].items(), key=lambda kv: -sum(
            v for k, v in state["ap"].items() if k.startswith(kv[0] + ":"))):
        cid = int(cid_s)
        pref = cid_s + ":"
        crow = [r for r in rows if r["cid"] == cid]
        st = cs.get("status") or {}
        mrow = (list((mkt.get("chains") or {}).get(cid_s) or []) + [None] * 4)[:4]
        aprs_c = [r["apr"] for r in crow if r.get("apr") is not None and r["ap"] >= 100_000]
        chains.append({
            "id": cid, "name": C.chain_name(cid), "short": C.chain_short(cid),
            "ap": round(sum(v for k, v in state["ap"].items() if k.startswith(pref))),
            "pools": len(crow), "positions": sum(1 for p in pos if p[0] == cid),
            "fees48h": round(sum(r.get("fees48h") or 0 for r in crow), 2),
            "inc_next48h": round(sum(r.get("inc_next48h") or 0 for r in crow), 2),
            "median_apr": round(statistics.median(aprs_c), 2) if aprs_c else None,
            "synced": bool(cs.get("synced")), "fee_hours": cs.get("fee_hours"),
            # fees are complete from here on: the 48-hour fee change needs 96 hours after it
            "fee_from": max(int(cs["fee_from"]), int(state.get("fee_complete_from") or 0)) if cs.get("fee_from") else None,
            "ok": st.get("ok", False), "error": st.get("error"), "checked": st.get("at"),
            "head": cs.get("head"), "cooldown_h": round(chain_cooldown(state, cid, cooldown) / HOUR, 2),
            # DefiLlama for both, so the share compares like with like; DexScreener's sum of the Aero pools aside
            "aero_vol24h": mrow[2], "legacy_vol24h": mrow[3], "dex_vol24h": mrow[1], "aero_pools_vol24h": mrow[0],
            "top_pairs": (mkt.get("top") or {}).get(cid_s) or [],
            "share": _r4(MD.chain_share(mkt, cid)),
            "share_24h": _r4(MD.chain_share(mkt, cid, ago=24 * HOUR, now=now)),
            "share_7d": _r4(MD.chain_share(mkt, cid, ago=7 * 24 * HOUR, now=now)),
        })
    for cid in params.get("chains", []):
        if str(cid) not in state["chains"]:
            chains.append({"id": cid, "name": C.chain_name(cid), "short": C.chain_short(cid), "ap": 0,
                           "pools": 0, "positions": 0, "ok": False, "error": "chain non configurata"})

    # incentive programs that start soon or just started
    upcoming = []
    for pid, p in state["incentives"].items():
        if p["start"] < now - 2 * HOUR or p["start"] > now + 48 * HOUR:
            continue
        price = prices.get(p["tok"])
        dec = (state["erc20"].get(p["tok"]) or {}).get("dec", 18)
        amount = int(p["amt"]) / 10 ** dec
        upcoming.append({"id": pid, "pool": A.gauge_name(state, p["g"]), "chain": C.chain_short(A.chain_of(p["g"])),
                         "label": A.pool_label(state, p["g"]), "key": p["g"],
                         "token": (state["erc20"].get(p["tok"]) or {}).get("sym", A.addr_of(p["tok"])[:8]),
                         "amount": amount, "usd": round(amount * price, 2) if price else None,
                         "start": p["start"], "end": p["end"], "ap": round(state["ap"].get(p["g"], 0))})
    upcoming.sort(key=lambda r: r["start"])

    # my positions, chain by chain
    mine = []
    for tid in cfg.get("my_positions", []):
        found = False
        for cid_s, cs in state["chains"].items():
            t = cs.get("tokens", {}).get(str(tid))
            if not t or not sum(t["a"].values()):
                continue
            found = True
            cid = int(cid_s)
            end = cooldown_end(t, chain_cooldown(state, cid, cooldown))
            mine.append({"id": int(tid), "cid": cid, "chain": C.chain_short(cid), "saero": round(sum(t["a"].values())),
                         "ends": end, "free": end <= now,
                         "pools": [[A.gauge_name(state, g), round(a)] for g, a in
                                   sorted(t["a"].items(), key=lambda kv: -kv[1])]})
        if not found:
            mine.append({"id": int(tid), "missing": True})

    aprs = [r["apr"] for r in rows if r.get("apr") is not None and r["ap"] >= 1_000_000]
    ids = {p[1] for p in pos}
    active_ids = {p[1] for p in pos if p[5]}
    return {
        "generated": now, "cooldown_h": round(cooldown / HOUR, 2), "aero_usd": aero_usd,
        # ETH on Base and each chain's gas coin (through its wrapped token), for whoever needs gas and message fees
        # in dollars
        "eth_usd": prices.get(A.tkey(C.BASE_CHAIN, "0x4200000000000000000000000000000000000006")),
        "gas_usd": {str(cid): (1.0 if w is None else prices.get(A.tkey(cid, w))) for cid, w in GAS_WRAPPED.items()},
        "status": status or {}, "routing_errors": routing_errors or {},
        "totals": {"ap_total": round(sum(state["ap"].values())),
                   "ap_base": round(sum(v for k, v in state["ap"].items() if A.chain_of(k) == C.BASE_CHAIN)),
                   "positions": len(ids), "active_positions": len(active_ids),
                   "by_chain": {c["name"]: c["ap"] for c in chains if c.get("ap")},
                   "median_apr_1m": round(statistics.median(aprs), 2) if aprs else None},
        "chains": chains,
        "waves": [{"h": w["h"], "active": round(w["active"]), "all": round(w["all"])} for w in waves],
        "calendar": cal[:150],
        "pools": rows,
        "incentives_upcoming": upcoming[:60],
        "mine": mine,
        "alerts": state.get("alert_log", [])[-40:][::-1],
    }


SHARD = 1000
PEER_GROUPS = (100_000, 10_000)    # positions with at least this many allocated sAERO, for the viewer's ranking
PEER_WINDOWS = (24, 168)          # hours


def _peers(book, alloc, last, rates, total, now, h0):
    """{threshold: {"n": positions, window: {"m": [...], "avg": ...}}}: for every position with at least `threshold`
    allocated sAERO, what one of its allocated votes earned per second over the window as a multiple of the market
    (x100, rounded, best first), and the group's average weighted by votes. A position counts once it has been
    earning, or allocated, for at least half the window; one that earned nothing counts as zero."""
    out = {}
    pp = book.get("p") or {}
    for thr in PEER_GROUPS:
        group = {t: a for t, a in alloc.items() if a >= thr}
        g = {"n": len(group)}
        for n in PEER_WINDOWS:
            mk = rates.get(n, 0.0) / total if total > 0 else 0.0
            if mk <= 0:
                continue
            ms, usd_s, votes = [], 0.0, 0.0
            for t, a in group.items():
                pe = pp.get(t)
                if pe:
                    usd, secs = E.windows(pe, now, h0)[n]
                else:
                    usd, secs = 0.0, max(0, now - max(last.get(t, now), now - n * HOUR))
                if secs < n * HOUR / 2:
                    continue
                ms.append(round(usd / secs / a / mk * 100))
                usd_s += usd / secs
                votes += a
            ms.sort(reverse=True)
            g[str(n)] = {"m": ms, "avg": round(usd_s / votes / mk * 100) if votes > 0 else None}
        out[str(thr)] = g
    return out


def positions_export(state, params, now, gone=None, past=None):
    """Every position on every chain with its cooldown end and what it has earned, so the page can show the
    viewer's own positions.

    Split by position number (SHARD numbers per file) so the page downloads only the files it needs.
    Returns (index, {shard: {"names": [...], "keys": [...], "p": {id: [[chainId, cooldown end, sAERO, active,
    moves, [[pool index, sAERO], ...], time of its last allocation, share of its votes expected to leave its pools over
    the next 47 hours (others.py, averaged over the hours), what its votes weigh now in the pools' rewards managers
    per allocated sAERO (1 for a permanent stake, less as a stake nears its end; None until read)], ...]},
    "r": {id: earnings.summary with pool indexes, plus [last allocation change, USD since then, export time] when
    that change was in the last 4 days},
    "l": {id: [[chainId, time, [[pool index, sAERO], ...]], ...]} the allocations of the last 8 days, only for the
    positions that moved in them (others.past_allocations): with poolhist.json the page works out hour by hour what a
    position earned, and where}}).
    """
    cooldown = params["cooldown"]
    shards = {}

    def shard(tid):
        return shards.setdefault(int(tid) // SHARD, {"names": [], "keys": [], "idx": {}, "p": {}, "r": {}, "l": {}})

    def pool_index(sh, g):
        if g not in sh["idx"]:
            sh["idx"][g] = len(sh["keys"])
            sh["keys"].append(g)
            sh["names"].append(A.gauge_name(state, g))
        return sh["idx"][g]

    alloc, last = {}, {}
    for cid, tid, t, size, end, active in positions(state, cooldown):
        alloc[tid] = alloc.get(tid, 0.0) + size
        last[tid] = max(last.get(tid, 0), int(t.get("last") or 0))
        sh = shard(tid)
        pools = [[pool_index(sh, g), round(a)] for g, a in sorted(t["a"].items(), key=lambda kv: -kv[1])]
        vw = (state["chains"][str(cid)].get("vw") or {}).get(tid) or {}
        wf = (round(sum(A.vote_weight(vw.get(g), a, now) for g, a in t["a"].items()) / size, 4)
              if size > 0 and all(g in vw for g in t["a"]) else None)
        sh["p"].setdefault(tid, []).append([cid, end, round(size), 1 if active else 0, t.get("n", 0), pools,
                                            int(t.get("last") or 0), (gone or {}).get(int(tid), 0), wf])
    book = state.get("earnings") or {}
    keys = E.gauge_keys(book)
    h0 = int(book.get("h0") or now - now % HOUR)
    # the market: what an allocated sAERO earned on average over each window. Every allocated position counts, with
    # what it earned per second over its own window (nothing if it earned nothing), against all the allocation
    rates = {}
    for tid in alloc:
        pe = (book.get("p") or {}).get(tid)
        for n, (usd, secs) in (E.windows(pe, now, h0).items() if pe else ()):
            if secs > 0:
                rates[n] = rates.get(n, 0.0) + usd / secs
    total = sum(alloc.values())
    market = {str(n): float(f"{v / total:.6g}") for n, v in rates.items()} if total > 0 else {}
    peers = _peers(book, alloc, last, rates, total, now, h0)
    for tid, pe in (book.get("p") or {}).items():
        sh = shard(tid)
        r = E.summary(pe, now, keys, h0)
        r[7] = [[pool_index(sh, g), v] for g, v in sorted(r[7].items(), key=lambda kv: -kv[1]) if v >= 0.01]
        # what it earned since its last allocation change, when that was in the last 4 days: [since, USD, until]
        got = E.since(pe, last.get(tid, 0), now, h0)
        if got is not None:
            r.append([last[tid], round(got, 4), now])
        sh["r"][tid] = r
    for tid, rows in (past or {}).items():
        sh = shard(tid)
        sh["l"][tid] = [[cid, ts, [[pool_index(sh, g), round(a)] for g, a in al.items()]] for cid, ts, al in rows]
    index = {"v": 4, "generated": now, "cooldown_h": round(cooldown / HOUR, 2), "shard": SHARD,
             "shards": sorted(shards), "earnings_from": (state.get("earnings") or {}).get("from"),
             # USD per second earned by one allocated sAERO, by window in hours (168: 7 days)
             "market": market, "market_alloc": round(total),
             # positions of at least 100k and 10k allocated sAERO: what each of their allocated votes earned per window,
             # in hundredths of the market ("m", best first), and the group's average; see _peers
             "peers": peers,
             "chains": {cid: C.chain_short(cid) for cid in sorted({int(c) for c in state["chains"]})}}
    return index, {k: {"generated": now, "names": v["names"], "keys": v["keys"], "p": v["p"], "r": v["r"],
                        "l": v["l"]} for k, v in shards.items()}
