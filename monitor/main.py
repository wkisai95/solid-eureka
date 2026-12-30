"""Monitor sAERO: one run = read every Aero chain + markets, update state, publish snapshot, notify."""
import argparse
import datetime as dt
import gzip
import json
import os
import re
import shutil
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import time as wall_clock
from zoneinfo import ZoneInfo

from . import aero as A
from . import bestchoice as BC
from . import bootstrap as BS
from . import learn as LR
from . import lp as LP
from . import earnings as E
from . import alerts as N
from . import big as B
from . import chain as C
from . import market as M
from . import macro as MC
from . import marketdata as MD
from . import others as O
from . import repair as RP
from . import report as R
from . import stocks as S
from . import tracker as T
from . import trends as TR
from .rpc import Rpc

ROOT = Path(__file__).resolve().parent.parent


LOG_LINES = []
RPC = {}


def log(msg):
    line = f"[{dt.datetime.now(dt.timezone.utc):%H:%M:%S}] {msg}"
    LOG_LINES.append(line)
    print(line, flush=True)


def rpc_summaries():
    return {C.chain_short(cid): r.summary() for cid, r in RPC.items()}


def write_run_log(out):
    try:
        lines = LOG_LINES[-600:]
        for name, s in rpc_summaries().items():
            lines.append(f"rpc {name}: " + json.dumps(s))
        Path(out, "run.log").write_text("\n".join(lines) + "\n")
    except Exception as e:
        print("could not write run.log:", e)


def load_json(path, default=None):
    try:
        if str(path).endswith(".gz"):
            with gzip.open(path, "rt") as f:
                return json.load(f)
        return json.loads(Path(path).read_text())
    except FileNotFoundError:
        return default
    except Exception as e:
        log(f"could not read {path}: {e}")
        return default


def save_json(path, obj, gz=False):
    tmp = Path(str(path) + ".tmp")
    if gz:
        with gzip.open(tmp, "wt") as f:
            json.dump(obj, f, separators=(",", ":"))
    else:
        tmp.write_text(json.dumps(obj, separators=(",", ":"), ensure_ascii=False))
    tmp.replace(path)


def publish_site(out):
    """Copies the page, the app manifest, the service worker and the icons next to the data."""
    site = ROOT / "site"
    if site.is_dir():
        for f in site.iterdir():
            if f.is_file():
                shutil.copy(f, out / f.name)
    (out / ".nojekyll").write_text("")


def routing_targets(state, cfg, chains_cfg):
    """Largest pools on Base plus the largest ones of every other chain the aggregators cover."""
    rc = cfg["routing"]
    pinned = [k if ":" in k else f"8453:{k.lower()}" for k in rc.get("pinned_gauges", [])]
    by_ap = [k for k, _ in sorted(state["ap"].items(), key=lambda kv: -kv[1])]
    keys = pinned + [k for k in by_ap if A.chain_of(k) == C.BASE_CHAIN][: rc["top_pools"]]
    for cid_s, ccfg in chains_cfg.items():
        if int(cid_s) != C.BASE_CHAIN and (ccfg.get("kyber") or ccfg.get("velora")):
            keys += [k for k in by_ap if A.chain_of(k) == int(cid_s)][: rc.get("top_pools_other_chains", 3)]
    out = []
    for k in dict.fromkeys(keys):
        m = state["gauges"].get(k) or {}
        if m.get("pool") and m.get("t0") and m.get("t1"):
            out.append((k, A.chain_of(k), m["pool"], m["t0"], m["t1"]))
    return out


def tracker_settings(state, cfg, log):
    """Size of the simulation. It starts once and then keeps collecting: nothing in a run resets it. The size comes
    from the SIM_SIZE secret when set, else from config.json (tracker.size); when it changes the collection goes on
    with the new size (its APRs stay comparable) and tr["sizes"] keeps when."""
    tr = state.get("tracker")
    want = os.environ.get("SIM_SIZE", "").strip().replace("_", "").replace(".", "").replace(",", "")
    want = float(want) if want.isdigit() and 1000 <= float(want) <= 1e9 else None
    want = want or float(cfg.get("tracker", {}).get("size", 235_000))
    size = (tr or {}).get("size") or want
    if tr and want and want != float(tr.get("size") or 0):
        log(f"tracker: size {float(tr['size']):,.0f} -> {want:,.0f} sAERO")
        tr["size"] = size = want
        tr.setdefault("sizes", []).append([int(time.time()), size])
    return size, not tr


def run(args):
    cfg = json.loads((ROOT / "config.json").read_text())
    # personal settings come from repository secrets, never from public files
    private_ids = [int(x) for x in re.findall(r"\d+", os.environ.get("MY_POSITIONS", ""))]
    cfg["my_positions"] = sorted(set(int(x) for x in cfg.get("my_positions", [])) | set(private_ids))
    chains_cfg = cfg["chains"]
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    now = int(time.time())
    t_start = wall_clock()
    read_deadline = t_start + float(cfg.get("read_budget_s", 360))
    min_interval = int(os.environ.get("MIN_INTERVAL_S") or 0)
    if min_interval:
        # automatic runs (schedule and cycle) can overlap: skip when another run collected moments ago
        prev = load_json(out / "latest.json", {}) or {}
        gen = int(prev.get("generated") or 0)
        failed_since = int((prev.get("status") or {}).get("last_error_at") or 0) > gen
        if now - gen < min_interval and not failed_since:
            log(f"skipped: the last collection was {(now - gen) // 60} min ago")
            (out / ".skipped").write_text(str(now))
            return
    state = load_json(out / "state.json.gz")
    first_run = not state
    state = A.new_state(now) if first_run else A.migrate(state, now, log)
    status = {"started": now, "errors": [], "first_run": first_run,
              "trigger": os.environ.get("GITHUB_EVENT_NAME") or "local"}

    def rpc_for(cid):
        if cid not in RPC:
            ccfg = chains_cfg[str(cid)]
            RPC[cid] = Rpc(ccfg["rpc"], name=C.chain_short(cid), log=log, pace=float(ccfg.get("pace_s", 0)))
        return RPC[cid]

    base_rpc = rpc_for(C.BASE_CHAIN)
    params = C.read_params(base_rpc)
    listed = [c for c in params["chains"] if c != C.BASE_CHAIN] or [int(c) for c in chains_cfg if int(c) != C.BASE_CHAIN]
    chain_ids = [C.BASE_CHAIN] + [c for c in listed if str(c) in chains_cfg and not chains_cfg[str(c)].get("off")]
    skipped = [c for c in listed if c not in chain_ids]
    log(f"cooldown {params['cooldown'] / 3600:.2f} h, max reduction {params['max_reduction']} s, "
        f"AERO {params['aero']}, chains {params['chains']}" + (f", not configured {skipped}" if skipped else ""))
    for cid in chain_ids:
        A.chain_state(state, cid)
        rpc_for(cid)
    # Base times after the Denim upgrade (200 ms blocks since 5 Nov 2026): put back once, before anything reads them
    if first_run:
        state.setdefault("repairs", []).append(RP.DENIM)
    elif RP.DENIM not in state.setdefault("repairs", []):
        # if it fails the run stops with the state untouched: the old Base times must not mix with the new ones
        RP.denim(state, base_rpc, now, log, A.FEE_WINDOW)
        state["migrated_at"] = now          # what the repair moves is not news: this run's alerts stay quiet

    # what each chain still has to read of its allocation history (others.py), decided here: the workers only read
    bf_jobs = {cid: O.backfill_job(state, cid) for cid in chain_ids}

    # 1. events of every chain, read in parallel (each worker touches only its own chain state)
    def read_chain(cid):
        cs = state["chains"][str(cid)]
        rpc = RPC[cid]
        ccfg = chains_cfg[str(cid)]
        prev_last = int(cs.get("last_block") or 0)
        try:
            head, head_ts = A.chain_head(rpc, cid, cs, A.head_lag(cs, ccfg), now, log)
            if args.max_blocks and not cs.get("last_block"):
                cs["last_block"] = head - args.max_blocks
            lp = C.read_leaf_params(rpc)
            cs["params"] = {k: v for k, v in lp.items() if v is not None} or cs.get("params", {})
            if lp.get("local_voting") is not None:
                log(f"{C.chain_short(cid)}: local voting by operators {'open' if lp['local_voting'] else 'closed'}")
            events = A.fetch_voter_events(rpc, cid, cs, head, ccfg, log, deadline=read_deadline)
        except Exception as e:
            log(f"{C.chain_short(cid)}: read failed: {type(e).__name__}: {str(e)[:300]}")
            return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:200]}"}
        try:
            # the voter events above are already counted as read: a fee failure must not drop them
            events += A.fetch_reward_events(rpc, cid, cs, head, log, deadline=read_deadline, now=now)
        except Exception as e:
            log(f"{C.chain_short(cid)}: fee read failed: {type(e).__name__}: {str(e)[:300]}")
        try:
            # what each gauge has pending for its voters: with the transfers, the fees they earned (settle_accrual)
            A.read_pending(rpc, cid, cs, state, now, log)
        except Exception as e:
            cs.pop("pend_now", None)
            log(f"{C.chain_short(cid)}: pending fees not read: {type(e).__name__}: {str(e)[:200]}")
        try:
            # for the page's liquidity positions: the position manager and the price of every concentrated pool
            LP.read_chain(rpc, cid, cs, state, log)
        except Exception as e:
            log(f"{C.chain_short(cid)}: pool prices for positions not read: {type(e).__name__}: {str(e)[:200]}")
        bf = None
        try:
            # older allocations, a few windows per run, until the record of the last weeks is complete. A client of
            # its own: the run's one prefers the endpoints that served the small recent ranges, often not the ones
            # that take wide ranges of old blocks
            if bf_jobs.get(cid):
                hist = Rpc(ccfg["rpc"], name=C.chain_short(cid) + " (history)", log=log, pace=float(ccfg.get("pace_s", 0)))
                bf = O.backfill(hist, cid, cs, ccfg, bf_jobs[cid], read_deadline, log)
        except Exception as e:
            log(f"{C.chain_short(cid)}: allocation history not read: {type(e).__name__}: {str(e)[:200]}")
        return {"ok": True, "events": events, "head": head, "prev_last": prev_last, "bf": bf}

    with ThreadPoolExecutor(max_workers=len(chain_ids)) as ex:
        results = dict(zip(chain_ids, ex.map(read_chain, chain_ids)))

    # 2. apply and refresh chain by chain
    new_programs = []
    first_read = set()        # chains read successfully for the first time: their backlog is not news
    for cid in chain_ids:
        cs = state["chains"][str(cid)]
        res = results[cid]
        cs["status"] = {"ok": res["ok"], "error": res.get("error"), "at": now if res["ok"] else
                        (cs.get("status") or {}).get("at")}
        if not res["ok"]:
            status["errors"].append(f"{C.chain_short(cid)}: {res['error']}")
            continue
        if cs.get("ts_drift"):
            status["errors"].append(f"{C.chain_short(cid)}: the block clock is off by {cs['ts_drift']['by']:+d} s, "
                                    f"block times read from the chain")
        if not cs.get("first_ok"):
            cs["first_ok"] = now
            first_read.add(cid)
        rpc = RPC[cid]
        try:
            cd = (cs.get("params") or {}).get("cooldown") or params["cooldown"]
            A.apply_events(state, cid, res["events"], cd)
            O.record(state, cid, res["events"], res.get("prev_last"))
            O.merge_backfill(state, cid, res.get("bf"), log)
            A.refresh_metadata(rpc, cid, state, log)
            A.refresh_tokens(rpc, cid, state, cfg, log)
            A.refresh_metadata(rpc, cid, state, log)   # gauges found while rebuilding positions
            programs = A.refresh_incentives(rpc, cid, state, now, log)
            if cid not in first_read:
                new_programs += programs
            A.refresh_metadata(rpc, cid, state, log)   # symbols of reward tokens
            A.refresh_allocation_power(rpc, cid, state, now, log)
            A.refresh_eligibility(rpc, cid, state, now, log)
        except Exception as e:
            cs["status"] = {"ok": False, "error": f"{type(e).__name__}: {str(e)[:200]}", "at": now}
            status["errors"].append(f"{C.chain_short(cid)}: {e}")
            log(f"{C.chain_short(cid)}: refresh failed: {traceback.format_exc()[-600:]}")
            continue
        try:
            # what each position's votes weigh in its pools' rewards managers: what the earnings are split by
            A.refresh_vote_weights(rpc, cid, state, now, log)
        except Exception as e:
            log(f"{C.chain_short(cid)}: vote weights not read: {type(e).__name__}: {str(e)[:200]}")
    A.record_ap_history(state, now)
    if not state["chains"][str(C.BASE_CHAIN)]["status"].get("ok"):
        raise RuntimeError("Base could not be read: " + str(results[C.BASE_CHAIN].get("error")))

    # the Autopilot relays and the biggest positions: who they are and how they move
    try:
        B.refresh(RPC[C.BASE_CHAIN], state, cfg, now, log)
    except Exception:
        status["errors"].append("autopilot: " + traceback.format_exc()[-200:])
        log(f"autopilot/top positions failed: {traceback.format_exc()[-600:]}")

    # 3. prices, rewards, simulation, routing
    want = {A.tkey(C.BASE_CHAIN, params["aero"])}
    want |= {A.tkey(p[1], p[3]) for p in state["fees_pending"]}
    want |= {p["tok"] for p in state["incentives"].values()}
    want |= {A.tkey(p.get("chain", C.BASE_CHAIN), p["tok"]) for p in state["incentives_pending"]}
    targets = routing_targets(state, cfg, chains_cfg)
    for k, cid, pool, t0, t1 in targets:
        want |= {A.tkey(cid, t0), A.tkey(cid, t1)}
    want |= A.accrual_tokens(state)
    # cached prices that cannot be right for their asset go first, so the right one is read again in this run
    bad_prices = M.scrub(state["prices"], state["erc20"], log)
    want |= {k for k, _, _ in bad_prices}
    prices = M.fetch_prices(want, state["prices"], now, log, chains_cfg, state["erc20"],
                            state.setdefault("dex_slugs", {}))
    new_inc, _ = A.settle_rewards(state, prices, now, log)
    new_inc = list(dict.fromkeys(new_inc + new_programs))
    # the fees each pool earned in this run, measured on its gauge (the transfers only move them, on a claim)
    fresh_fees = A.settle_accrual(state, prices, now, log)
    mispriced = A.repair_mispriced(state, bad_prices, prices, now, log) if bad_prices else {}
    measured_back = []
    if any(int(cs.get("acc_from") or 0) == now and not cs.get("acc_backfill") for cs in state["chains"].values()):
        # the gauges are measured for the first time: their last two days too, where old state can be read
        def old_state_rpc(cid):
            ccfg = chains_cfg[str(cid)]
            return Rpc(ccfg["rpc"], name=C.chain_short(cid) + " (old state)", log=log, pace=float(ccfg.get("pace_s", 0)))
        try:
            measured_back = A.backfill_accrual(state, old_state_rpc, prices, now, log)
        except Exception:
            status["errors"].append("fees backfill: " + traceback.format_exc()[-200:])
            log(f"fees backfill failed: {traceback.format_exc()[-600:]}")
        state["migrated_at"] = now      # the pools' fees change measure: this run's alerts stay quiet
    # the hours of the last 48 not measured yet (a chain whose old state reached less far back): estimated from
    # the measured fees per dollar traded, instead of the transfers that carried days of fees at once
    for cid, (lo, th) in A.estimate_unmeasured(state, now).items():
        log(f"{C.chain_short(int(cid))}: fees before {(now - th) / 3600:.0f} hours ago estimated from the measured ones")

    # hourly market snapshot (pool volumes, pair volume on every DEX, Aero share per chain), kept as history
    if not args.no_market:
        try:
            MD.discover(state, now, log)
            markets_read = MD.refresh(state, chains_cfg, now, log)
        except Exception as e:
            markets_read = False
            status["errors"].append(f"market: {e}")
            log(f"market data failed: {traceback.format_exc()[-400:]}")
        # tokenized stocks on Base and Robinhood Chain, once an hour
        try:
            S.refresh(state, cfg, rpc_for, now, log, markets_read=markets_read)
        except Exception as e:
            status["errors"].append(f"stocks: {e}")
            log(f"stocks failed: {traceback.format_exc()[-400:]}")
        # pools worth starting: where the pairs of the little-voted gauges trade on other DEXes
        try:
            BS.refresh(state, chains_cfg, now, log, busy=markets_read)
        except Exception:
            log(f"bootstrap failed: {traceback.format_exc()[-400:]}")

    # paper allocation of a fixed size, followed through every cooldown
    # options loaded from the page ("Carica queste opzioni nella simulazione"): kept until the next load
    raw_opts = (os.environ.get("OPTIONS_JSON") or "").strip()
    if raw_opts:
        try:
            state["options"] = {**T.parse_options(json.loads(raw_opts)), "at": now}
            log("options: loaded from the page: " + T.describe_options(state["options"]))
        except Exception as e:
            status["errors"].append(f"options: {e}")
            log(f"options: not loaded ({str(e)[:160]})")
    T.OPTIONS.clear()
    T.OPTIONS.update(state.get("options") or {})
    if T.OPTIONS:
        log("options: " + T.describe_options(T.options()))
    size, restart = tracker_settings(state, cfg, log)
    if restart:
        state["tracker"] = T.new_tracker(size, now)
        log(f"tracker: new collection with {size:,.0f} sAERO")
    tr = state["tracker"]
    gone = T.prune(tr)
    if gone:
        log("tracker: methods no longer simulated, records dropped: " + ", ".join(gone))
    if "broken_prices_1" not in state.setdefault("repairs", []):
        T.repair_broken_prices(tr, now, log)
        state["repairs"].append("broken_prices_1")
    aero_key = A.tkey(C.BASE_CHAIN, params["aero"])
    T.repair_history(tr, state, log)
    T.accrue(tr, state, prices, fresh_fees, now, params["cooldown"])
    # fees that had waited and were credited in this run: the pool history spreads them like the fee hours do
    waited = state.pop("respread", None) or {}
    if "held_1" not in state["repairs"]:
        # (the three pools whose fees the old rule kept waiting for a day and more, until 13 Nov 2026 08:51 UTC)
        waited.update({k: min(RP.HELD_1_FROM, waited.get(k, now)) for k in RP.HELD_1 if k in state["gauges"]})
        state["repairs"].append("held_1")
    if waited:
        T.respread(tr, state, prices, waited, now, log)
    if mispriced:
        # fee hours priced with a broken price: out of the pool history, the saved forecasts and the alerts too
        T.repair_mispriced(tr, state, prices, mispriced, now, log)
        TR.drop_mispriced(state, mispriced)
        state["migrated_at"] = now
    # what every real position earns, for the page's "I tuoi sAERO"
    try:
        E.accrue(state, prices, fresh_fees, now, log)
        if measured_back:
            E.rebuild_hours(state, prices, now, log)
        if mispriced:
            E.take_off(state, mispriced, now, log)
    except Exception:
        status["errors"].append("earnings: " + traceback.format_exc()[-200:])
        log(f"earnings failed: {traceback.format_exc()[-600:]}")
    # the other allocators: what they are likely to do in the next 47 hours (the page's option, and the simulation's)
    try:
        O.update(state, now, log, cooldown=params["cooldown"])
    except Exception:
        status["errors"].append("others: " + traceback.format_exc()[-200:])
        log(f"others failed: {traceback.format_exc()[-600:]}")
    latest_reco = T.snapshot(tr, state, prices, now, params["cooldown"], params["max_gauges"])
    # the radar learns from its suggestions: keeps them, settles them one cooldown later, tries other settings daily
    LR.settle(tr, state, prices, now, params["cooldown"])
    LR.record(tr, state, prices, now, params["cooldown"], latest_reco)
    LR.fit(tr, state, now, params["cooldown"], params["max_gauges"], log)
    tracker_report = T.summary(tr, state, now, prices.get(aero_key), params["cooldown"], latest_reco)
    tracker_report["learn"] = LR.summary(tr, state, now)
    log(f"tracker: size {size:,.0f}, " + ", ".join(
        f"{x['id']} {x['usd_total']:.2f} USD in {x['hours']:.1f} h, now {x['now']['pred_47h']:.2f} USD/47h on "
        f"{len(x['now']['pools'])} pools (" + " ".join(f"{c} {pc}%" for c, _, pc in x["now"]["chains"]) + ")"
        for x in tracker_report["strategies"]))
    log("tracker: realized per day by the allocations saved every run (" + tracker_report["rank_by"] + "): " + ", ".join(
        f"{x['id']} {x['perf']['rate_' + tracker_report['rank_by']]}" for x in
        sorted(tracker_report["strategies"], key=lambda x: tracker_report["ranking"].index(x["id"]))))

    routing, routing_errors = {}, {}
    if not args.no_routing and now - state.get("last_routing", 0) >= 55 * 60:
        state["last_routing"] = now
        aero_pools = {}
        for k, m in state["gauges"].items():
            if m.get("pool"):
                aero_pools.setdefault(A.chain_of(k), set()).add(m["pool"])
        try:
            routing, routing_errors = M.routing_share(targets, aero_pools, prices, state["erc20"],
                                                      cfg["routing"]["usd_sizes"], chains_cfg, log)
            R.record_routing(state, routing, now)
        except Exception as e:
            status["errors"].append(f"routing: {e}")
            log(f"routing failed: {e}")

    status["rpc"] = rpc_summaries()
    status["finished"] = int(time.time())
    status["seconds"] = round(wall_clock() - t_start, 1)
    report = R.build(state, params, prices, now, cfg, routing_errors, status)
    try:
        O.annotate(state, report.get("pools") or [])
        report["others"] = O.summary(state)
    except Exception:
        log(f"others report failed: {traceback.format_exc()[-400:]}")
    try:
        report["big"] = B.report(state, now, lambda cid: R.chain_cooldown(state, cid, params["cooldown"]),
                                 R.cooldown_end)
    except Exception:
        log(f"autopilot report failed: {traceback.format_exc()[-600:]}")
    report["block"] = state["chains"][str(C.BASE_CHAIN)].get("head")
    report["page_url"] = N.page_url(cfg)
    report["repo"] = os.environ.get("GITHUB_REPOSITORY") or cfg.get("repo")

    # notifications
    tz = ZoneInfo(cfg.get("timezone", "Europe/Rome"))
    local = dt.datetime.fromtimestamp(now, tz)
    fresh = N.evaluate(report, state, cfg, now, new_inc)
    quiet = first_run or state.get("migrated_at") == now
    if quiet:
        # the backlog of a first read is not news: remember it silently
        for a in fresh:
            if not a.get("private"):
                state["alerts"][a["key"]] = now
        fresh = [a for a in fresh if a.get("private")]
        if first_run:
            state["last_digest"] = local.strftime("%Y-%m-%d")
    if N.topic_of(cfg) and not state.get("welcome_sent"):
        fresh.insert(0, {"key": f"welcome:{now}", "prio": 3, "tags": ["satellite"],
                         "title": "Monitor sAERO attivo",
                         "body": f"Controllo Aero ogni 5 minuti su {len(chain_ids)} chain. Ora seguo "
                                 f"{report['totals']['positions']} posizioni e {len(report['pools'])} pool. "
                                 f"Ti scrivo qui quando succede qualcosa di rilevante, più un riepilogo ogni mattina."})
        state["welcome_sent"] = True
    if os.environ.get("TEST_NOTIFY") == "true":
        fresh.insert(0, {"key": f"test:{now}", "prio": 3, "tags": ["white_check_mark"],
                         "title": "Notifica di prova", "body": "Se leggi questo messaggio, le notifiche funzionano."})
    if local.hour >= cfg.get("digest_hour", 8) and state.get("last_digest") != local.strftime("%Y-%m-%d"):
        fresh.append(N.digest(report, cfg, now))
        state["last_digest"] = local.strftime("%Y-%m-%d")
    if fresh:
        N.send(fresh, cfg, log, now, state)
    report["alerts"] = state.get("alert_log", [])[-40:][::-1]

    # keepalive marker for the workflow (scheduled runs stop after 60 days without commits)
    if now - state.get("keepalive", now) > 25 * 86400:
        (out / ".keepalive_needed").write_text(str(now))
        state["keepalive"] = now

    public_report = {k: v for k, v in report.items() if k != "mine"}
    public_report["personal_alerts"] = bool(cfg["my_positions"]) and bool(N.topic_of(cfg))
    try:
        # fees expected in the next 48 hours by the forecast that the backtest finds most accurate (trends.py)
        # «Best choice (probably)»: the fees and votes models, and their forecast for every pool
        MC.refresh(state, now, log)
        BC.update(state, now, log)
        TR.verify(state, now, log, model=BC.annotate(state, public_report.get("pools") or [], now, log))
        sc = TR.scores(state)
        for p in public_report.get("pools") or []:
            f = TR.forecast(state, p["key"], now, sc) if p.get("key") else None
            if f:
                p["pred48"], p["pred_by"] = round(f[0], 2), f[1]
                if f[2]:
                    p["pred_err"] = round(f[2], 3)
                if f[3]:
                    p["ap_drift"] = round(f[3], 3)     # how its votes moved in the 48 hours after past forecasts
    except Exception:
        log(f"forecast failed: {traceback.format_exc()[-400:]}")
    save_json(out / "latest.json", public_report)
    try:
        save_json(out / "lp.json", LP.export(state, cfg, now, params["aero"], public_report.get("aero_usd"), log))
    except Exception:
        log(f"lp.json not written: {traceback.format_exc()[-400:]}")
    try:
        past = O.past_allocations(state, now)
    except Exception:                       # the page then shows the hours of the current allocation only
        past = {}
        log(f"past allocations not written: {traceback.format_exc()[-300:]}")
    pos_index, pos_shards = R.positions_export(state, params, now, O.expected_gone(state), past)
    pos_dir = out / "pos"
    pos_dir.mkdir(exist_ok=True)
    for old in pos_dir.glob("*.json"):
        if int(old.stem) not in pos_shards:
            old.unlink()
    for k, shard in pos_shards.items():
        save_json(pos_dir / f"{k}.json", shard)
    save_json(out / "positions.json", pos_index)
    save_json(out / "tracker.json", tracker_report)
    save_json(out / "poolhist.json", T.pool_history(tr, now))
    try:
        # fee tendencies by weekday and catalyst days, from each pool's hourly candles
        TR.refresh(state, now, log)
        names = {p["key"]: (p["name"], p["chain"], p.get("fpv")) for p in public_report.get("pools") or []}
        trends_report = TR.export(state, names, now)
        trends_report["bc"] = BC.export(state)
        trends_report["macro"] = MC.export(state, now)
        save_json(out / "trends.json", trends_report)
    except Exception:
        log(f"trends failed: {traceback.format_exc()[-400:]}")
    try:
        save_json(out / "others.json", O.export(state, now))
    except Exception:
        log(f"others export failed: {traceback.format_exc()[-400:]}")
    try:
        save_json(out / "bootstrap.json", BS.export(state, public_report, prices, now))
    except Exception:
        log(f"bootstrap export failed: {traceback.format_exc()[-400:]}")
    try:
        save_json(out / "stocks.json", S.export(state, now))
    except Exception:
        log(f"stocks export failed: {traceback.format_exc()[-400:]}")
    save_json(out / "state.json.gz", state, gz=True)
    publish_site(out)
    write_run_log(out)
    log(f"done in {wall_clock() - t_start:.0f}s: {len(report['pools'])} pools on {len(chain_ids)} chains, "
        f"{len(report['calendar'])} calendar rows, {len(report['incentives_upcoming'])} upcoming incentives, "
        f"latest.json {(out / 'latest.json').stat().st_size / 1024:.0f} KB, "
        f"state {(out / 'state.json.gz').stat().st_size / 1024:.0f} KB")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="out")
    ap.add_argument("--max-blocks", type=int, default=0, help="limit the first backfill (testing)")
    ap.add_argument("--no-routing", action="store_true")
    ap.add_argument("--no-market", action="store_true")
    args = ap.parse_args()
    try:
        run(args)
    except Exception:
        traceback.print_exc()
        log("run failed: " + traceback.format_exc()[-800:])
        # record the failure for the page, keep the previous data untouched
        out = Path(args.out)
        latest = load_json(out / "latest.json", {}) or {}
        fails = latest.get("status", {}).get("consecutive_failures", 0) + 1
        latest.setdefault("status", {})
        latest["status"].update({"last_error": traceback.format_exc()[-1500:], "last_error_at": int(time.time()),
                                 "consecutive_failures": fails})
        out.mkdir(parents=True, exist_ok=True)
        if RPC:
            latest["status"]["rpc"] = rpc_summaries()
        save_json(out / "latest.json", latest)
        write_run_log(out)
        publish_site(out)
        if fails in (12, 72):                       # about an hour and six hours of runs, one every 5 minutes
            cfg = json.loads((ROOT / "config.json").read_text())
            state = load_json(out / "state.json.gz", {"alerts": {}}) or {"alerts": {}}
            N.send([{"key": f"fail:{int(time.time())}", "prio": 4, "tags": ["warning"],
                     "title": "Monitor sAERO non riesce a leggere i dati",
                     "body": f"Le ultime {fails} esecuzioni sono fallite. Controllo GitHub Actions per i dettagli."}],
                   cfg, log, int(time.time()), state)
        sys.exit(0)


if __name__ == "__main__":
    main()
