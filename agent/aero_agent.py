"""Aero agent: runs a sAERO position the way the radar suggests.

At every run (put it in cron every 15 minutes):

1. what the wallet holds from earlier claims is converted to USDC (KyberSwap, on Base, OP, Arbitrum and Ethereum) and
   sent to the main wallet; on the chains without an aggregator (Ink, Robinhood, Elysium, Arc) the tokens are sent
   to the main wallet as they are (FORWARD_RAW=0 keeps them);
2. when the position's cooldown is over: the rewards of every chain are claimed to this wallet (one transaction on
   Base, cross-chain messages paid in ETH), then the position is allocated as the radar's simulation suggests now
   (tracker.json of the monitor, position «learned» or «radar»).

Nothing is sent without --send: a dry run prints every transaction it would send. With --send each transaction is
first simulated from the wallet and sent only if the simulation passes. The agent never touches the sAERO position
itself (no transfer, no approval of it) and sends money only to MAIN_WALLET.

Moving allocation power from one chain to another goes through messages between chains whose behaviour this code
cannot check before sending: it runs only with --cross-chain. Without it, the agent keeps each chain's share of
power where it is and follows the radar inside those chains.

Settings (environment, or a .env file next to this one): see agent/README.md.
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from eth_abi import decode, encode
from eth_hash.auto import keccak

HERE = Path(__file__).resolve().parent
BASE = 8453
ESCROW = "0xbf7977e1521e9a3032bf7243ee4712f311f13915"       # sAERO (VotingEscrow), Base
VOTER = "0x49d7d4f17ec56ef8fa04e464af5d1a4942cc31e6"        # root Voter, Base
LEAF = "0x382409fad8503fbcdbb27a4211551fa03e884078"         # LeafVoter, same address on every chain
ROOT_ORCH = "0x4f347fec2aeb8fdb569045af4d0806ee7f7f6194"    # Base's message orchestrator (adapters, fee quotes)
LEAF_ORCH = "0x7ea1079604af6da2282b80f4cdc6cea7b07914fe"    # the only caller a leaf voter takes messages from
KYBER_ROUTER = "0x6131b5fae19ea4f9d964eac0408e4408b66337b5"  # KyberSwap MetaAggregationRouterV2, every chain
KYBER = {8453: "base", 10: "optimism", 42161: "arbitrum", 1: "ethereum"}
USDC = {8453: "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913", 10: "0x0b2c639c533813f4aa9d7837caf62653d097ff85",
        42161: "0xaf88d065e77c8cc2239327c5edb3a432268e5831", 1: "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"}
NAMES = {8453: "Base", 10: "OP", 1: "Ethereum", 42161: "Arbitrum", 57073: "Ink", 4663: "Robinhood", 5042: "Arc",
         99901: "Elysium"}
RPCS = {8453: ["https://base-rpc.publicnode.com", "https://mainnet.base.org"],
        10: ["https://optimism-rpc.publicnode.com", "https://mainnet.optimism.io"],
        1: ["https://ethereum-rpc.publicnode.com", "https://eth.drpc.org"],
        42161: ["https://arbitrum-one-rpc.publicnode.com", "https://arb1.arbitrum.io/rpc"],
        57073: ["https://rpc-gel.inkonchain.com", "https://rpc-qnd.inkonchain.com"],
        4663: ["https://rpc.mainnet.chain.robinhood.com", "https://robinhood.drpc.org"],
        5042: ["https://rpc.mainnet.arc.io", "https://rpc.quicknode.mainnet.arc.io"],
        99901: ["https://rpc.elysium.kinetiq.xyz", "https://elysium-rpc.publicnode.com"]}
DATA_URL = "https://raw.githubusercontent.com/wkisai95/solid-eureka/data/tracker.json"
MAX_CHECKPOINTS = 50
RECHECK = 3600               # a chain free to move is looked at again every hour
UINT_MAX = 2 ** 256 - 1

CLAIM_PARAMS = "(uint256,uint256,uint256,address,(address,uint256)[],(address,uint256,uint256)[])[]"
CHAIN_DISP = "(uint256,uint128,uint256,uint256)[]"
GAUGE_DISP = "(uint256,uint256,uint256,(address,uint128,bytes)[])[]"
SIG = {
    "claim_root": f"claimRewards(uint256,{CLAIM_PARAMS},address)",
    "claim_leaf": "claimRewards(uint256,address,(address,uint256)[],(address,uint256,uint256)[])",
    "allocate": f"allocate(uint256,{CHAIN_DISP},{GAUGE_DISP},address)",
    "approve": "approve(address,uint256)",
    "transfer": "transfer(address,uint256)",
}


def sel(sig):
    return keccak(sig.encode())[:4]


def cd(sig, types, args):
    return "0x" + (sel(sig) + encode(types, args)).hex()


def say(msg):
    print(time.strftime("%d/%m %H:%M:%S"), msg, flush=True)


class Revert(Exception):
    pass


class RPC:
    def __init__(self, chain, urls):
        self.chain, self.urls = chain, urls

    def __call__(self, method, params):
        last = None
        for u in self.urls:
            body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
            req = urllib.request.Request(u, data=body, headers={"Content-Type": "application/json",
                                                                "User-Agent": "aero-agent"})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    out = json.load(r)
            except (urllib.error.URLError, OSError, ValueError) as e:
                last = e
                continue
            if "error" in out:
                err = out["error"]
                if method in ("eth_call", "eth_estimateGas"):
                    raise Revert(f"{err.get('message')} {err.get('data') or ''}".strip())
                last = err
                continue
            return out["result"]
        raise ConnectionError(f"{NAMES.get(self.chain, self.chain)} {method}: {last}")

    def view(self, to, sig, types, args, out_types, frm=None, value=0):
        tx = {"to": to, "data": cd(sig, types, args)}
        if frm:
            tx["from"] = frm
        if value:
            tx["value"] = hex(value)
        res = self("eth_call", [tx, "latest"])
        return decode(out_types, bytes.fromhex(res[2:])) if out_types else res


class Agent:
    def __init__(self, env, send, cross_chain):
        self.env, self.send_on, self.cross = env, send, cross_chain
        self.key = None
        if env.get("AGENT_KEY_FILE"):
            self.key = Path(env["AGENT_KEY_FILE"]).expanduser().read_text().strip()
        elif env.get("AGENT_PRIVATE_KEY"):
            self.key = env["AGENT_PRIVATE_KEY"].strip()
        if self.key:
            from eth_account import Account
            self.acct = Account.from_key(self.key)
            self.me = self.acct.address.lower()
        else:
            self.acct = None
            self.me = (env.get("AGENT_ADDRESS") or "").lower()
        if send and not self.acct:
            sys.exit("--send needs the agent's key (AGENT_KEY_FILE)")
        if not self.me.startswith("0x") or len(self.me) != 42:
            sys.exit("AGENT_ADDRESS (or the key) is missing")
        self.main = (env.get("MAIN_WALLET") or "").lower()
        if not self.main.startswith("0x") or len(self.main) != 42 or self.main == self.me:
            sys.exit("MAIN_WALLET is missing or is the agent itself")
        chains = [int(c) for c in (env.get("CHAINS") or ",".join(str(c) for c in RPCS)).split(",") if c.strip()]
        self.rpc = {c: RPC(c, [u for u in (env.get(f"RPC_{c}") or "").split(",") if u] or RPCS[c]) for c in chains
                    if c in RPCS}
        self.strategy = env.get("STRATEGY", "learned")
        self.max_msg_eth = float(env.get("MAX_MESSAGE_FEE_ETH", "0.01"))
        self.slip_bps = int(env.get("SLIPPAGE_BPS", "100"))
        self.min_swap = float(env.get("MIN_SWAP_USD", "5"))
        self.forward_raw = env.get("FORWARD_RAW", "1") != "0"
        self.state_path = Path(env.get("AGENT_STATE", "~/.aero-agent/state.json")).expanduser()
        self.state = json.loads(self.state_path.read_text()) if self.state_path.exists() else {"tokens": {}}

    def save(self):
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps(self.state, indent=1))

    # ---- reading the position -------------------------------------------------------------------------------
    def token_id(self):
        if self.env.get("TOKEN_ID"):
            return int(self.env["TOKEN_ID"])
        b = self.rpc[BASE]
        n, = b.view(ESCROW, "balanceOf(address)", ["address"], [self.me], ["uint256"])
        if not n:
            sys.exit("the agent's wallet holds no sAERO position (or set TOKEN_ID)")
        tid, = b.view(ESCROW, "tokenOfOwnerByIndex(address,uint256)", ["address", "uint256"], [self.me, 0], ["uint256"])
        return tid

    def read(self, tid):
        b = self.rpc[BASE]
        owner, = b.view(ESCROW, "ownerOf(uint256)", ["uint256"], [tid], ["address"])
        ap, = b.view(ESCROW, "balanceOfNFT(uint256)", ["uint256"], [tid], ["uint256"])
        pos = {"id": tid, "owner": owner.lower(), "ap": ap, "chains": {}}
        for c, r in self.rpc.items():
            try:
                op, last, _z, alloc_c = r.view(LEAF, "tokenStates(uint256)", ["uint256"], [tid],
                                              ["address", "uint48", "bool", "uint128"])
                cool, = r.view(LEAF, "allocationCooldown()", [], [], ["uint48"])
                red, = r.view(LEAF, "accumulatedCooldownReduction(uint256)", ["uint256"], [tid], ["uint256"])
                gauges, = r.view(LEAF, "allocatedGauges(uint256)", ["uint256"], [tid], ["address[]"])
                reg, = r.view(LEAF, "FACTORY_REGISTRY()", [], [], ["address"])
                amounts = {}
                for g in gauges:
                    a, = r.view(LEAF, "allocations(uint256,address)", ["uint256", "address"], [tid, g], ["uint128"])
                    amounts[g.lower()] = a
                pos["chains"][c] = {"operator": op.lower(), "last": last, "cooldown": cool, "reduction": red,
                                    "power": alloc_c, "gauges": amounts, "registry": reg.lower()}
            except (ConnectionError, Revert) as e:
                say(f"{NAMES[c]}: non leggibile ({e}); resta fuori da questo giro")
        return pos

    def ends(self, pos):
        """When each chain's cooldown ends (0: nothing there, free now)."""
        return {c: (ch["last"] + ch["cooldown"] - ch["reduction"]) if (ch["power"] > 0 or ch["gauges"]) else 0
                for c, ch in pos["chains"].items()}

    # ---- rewards ----------------------------------------------------------------------------------------------
    def earned(self, tid, pos):
        """Per chain: the fee and incentive claims with something to take, and the tokens they pay in."""
        out = {}
        for c, ch in pos["chains"].items():
            r = self.rpc[c]
            fees, incs, toks = [], [], set()
            for g in ch["gauges"]:
                try:
                    rw, = r.view(ch["registry"], "gaugeToRewards(address)", ["address"], [g], ["address"])
                    pool, = r.view(ch["registry"], "gaugeToTarget(address)", ["address"], [g], ["address"])
                    f0, f1 = r.view(rw, "earnedFees(uint256,uint256)", ["uint256", "uint256"], [tid, MAX_CHECKPOINTS],
                                    ["uint256", "uint256"])
                    if f0 or f1:
                        fees.append((rw, MAX_CHECKPOINTS))
                        for fn in ("token0()", "token1()"):
                            t, = r.view(pool, fn, [], [], ["address"])
                            toks.add(t.lower())
                    n, = r.view(rw, "incentiveCount()", [], [], ["uint256"])
                    for i in range(1, n + 1):
                        e, = r.view(rw, "earnedIncentives(uint256,uint256,uint256)", ["uint256"] * 3,
                                    [tid, i, MAX_CHECKPOINTS], ["uint256"])
                        if e:
                            inc = r.view(rw, "incentive(uint256)", ["uint256"], [i],
                                         ["(address,uint256,uint256,uint48,uint48,address)"])[0]
                            incs.append((rw, i, MAX_CHECKPOINTS))
                            toks.add(inc[0].lower())
                except (ConnectionError, Revert) as e:
                    say(f"{NAMES[c]} {g}: premi non leggibili ({e})")
            if fees or incs:
                out[c] = {"fees": fees, "incs": incs, "tokens": sorted(toks)}
        return out

    def message_cost(self, c, data_leaf, n_bytes=480):
        """Gas limit and ETH for a message from Base to chain c that runs data_leaf on its LeafVoter."""
        used = int(self.rpc[c]("eth_estimateGas", [{"from": LEAF_ORCH, "to": LEAF, "data": data_leaf}, "latest"]), 16)
        gas = used * 3 // 2 + 200_000
        adapter, = self.rpc[BASE].view(ROOT_ORCH, "adapters(uint256)", ["uint256"], [c], ["address"])
        fee, = self.rpc[BASE].view(adapter, "quoteMessage(bytes,uint256,address)", ["bytes", "uint256", "address"],
                                   [b"\x00" * n_bytes, gas, self.me], ["uint256"])
        return gas, fee

    def claim(self, tid, pos):
        todo = self.earned(tid, pos)
        if not todo:
            say("Nessun premio da riscuotere.")
            return
        params, total = [], 0
        for c, e in todo.items():
            fees = [[a, m] for a, m in e["fees"]]
            incs = [[a, i, m] for a, i, m in e["incs"]]
            gas = value = 0
            if c != BASE:
                leaf = cd(SIG["claim_leaf"], ["uint256", "address", "(address,uint256)[]", "(address,uint256,uint256)[]"],
                          [tid, self.me, fees, incs])
                gas, value = self.message_cost(c, leaf)
            params.append([c, gas, value, self.me, fees, incs])
            total += value
            tokens = set(self.state["tokens"].get(str(c), [])) | set(e["tokens"])
            self.state["tokens"][str(c)] = sorted(tokens)
            say(f"Riscuoto su {NAMES[c]}: {len(fees)} fee, {len(incs)} incentivi"
                + (f", messaggio {value / 1e18:.5f} ETH" if value else ""))
        if total / 1e18 > self.max_msg_eth:
            say(f"Messaggi tra reti per {total / 1e18:.5f} ETH, sopra MAX_MESSAGE_FEE_ETH: non riscuoto.")
            return
        data = cd(SIG["claim_root"], ["uint256", CLAIM_PARAMS, "address"], [tid, params, self.me])
        self.tx(BASE, VOTER, data, total, "riscossione")
        self.save()

    # ---- allocation -------------------------------------------------------------------------------------------
    def target(self, pos):
        """The radar's allocation of now for the position, in power per gauge, by chain."""
        with urllib.request.urlopen(urllib.request.Request(self.env.get("DATA_URL", DATA_URL),
                                                           headers={"User-Agent": "aero-agent"}), timeout=30) as r:
            t = json.load(r)
        if time.time() - float(t.get("generated") or 0) > 2 * 3600:
            raise RuntimeError("i dati del radar hanno più di 2 ore: non alloco")
        s = next((x for x in t.get("strategies") or [] if x.get("id") == self.strategy), None)
        if not s or not s.get("alloc"):
            raise RuntimeError(f"nessuna allocazione «{self.strategy}» nei dati del radar")
        shares = {k: float(v) for k, v in s["alloc"].items() if float(v) > 0}
        if sum(shares.values()) > 1.0001:
            raise RuntimeError("le quote del radar superano il 100%")
        out = {}
        for k, sh in shares.items():
            c, g = k.split(":")
            out.setdefault(int(c), {})[g.lower()] = int(pos["ap"] * sh)
        return out

    def allocate(self, tid, pos, ready):
        """Allocates as the radar says on the chains whose cooldown is over (ready); the others stay as they are."""
        want = self.target(pos)
        have = {c: sum(ch["gauges"].values()) for c, ch in pos["chains"].items()}
        unknown = [c for c in want if c not in pos["chains"]]
        if unknown:
            say("Il radar usa reti che qui non si leggono: " + ", ".join(NAMES.get(c, str(c)) for c in unknown))
            want = {c: g for c, g in want.items() if c not in unknown}
        locked = {c for c in pos["chains"] if c not in ready}
        if locked:
            say("Ancora in cooldown: " + ", ".join(NAMES[c] for c in sorted(locked)) + " (restano come sono)")
        moves = {c for c in set(want) | set(have) if c != BASE and sum(want.get(c, {}).values()) != have.get(c, 0)}
        if locked & moves:
            # power cannot leave or reach a chain still in cooldown: there the radar waits
            moves -= locked
        if moves and not self.cross:
            # without cross-chain moves each chain keeps its power: the radar's choice inside each chain, scaled to it
            say("Il radar sposterebbe potere tra reti (" + ", ".join(NAMES[c] for c in sorted(moves))
                + "): senza --cross-chain resta dove è; seguo il radar dentro ogni rete.")
            kept = {}
            for c, ch in pos["chains"].items():
                cur = sum(ch["gauges"].values()) if c != BASE else pos["ap"] - sum(
                    sum(x["gauges"].values()) for cc, x in pos["chains"].items() if cc != BASE)
                w = want.get(c, {})
                tot = sum(w.values())
                if cur > 0 and tot > 0:
                    kept[c] = {g: a * cur // tot for g, a in w.items()}
                elif cur > 0 and ch["gauges"]:
                    kept[c] = dict(ch["gauges"])          # the radar has nothing there: as it is
            want = kept
        if self.cross:
            # a chain the radar leaves gets an empty allocation, which gives its power back
            for c in have:
                if c != BASE and have[c] > 0 and c not in want and c in ready:
                    want[c] = {}
        want = {c: g for c, g in want.items() if c in ready}
        chain_d, gauge_d, total = [], [], 0
        for c in sorted(want):
            gauges = [[g, a, b""] for g, a in sorted(want[c].items()) if a > 0]
            cur = pos["chains"].get(c, {}).get("gauges") or {}
            if set(cur) == {g for g, _, _ in gauges} and all(abs(cur[g] - a) <= max(cur[g], a) * 0.005
                                                            for g, a, _ in gauges):
                say(f"{NAMES[c]}: già allocata come dice il radar, non la tocco")
                continue
            gas = value = 0
            delta = sum(a for _, a, _ in gauges) - have.get(c, 0)
            if c != BASE:
                gas = 400_000 + 150_000 * len(gauges)
                adapter, = self.rpc[BASE].view(ROOT_ORCH, "adapters(uint256)", ["uint256"], [c], ["address"])
                value, = self.rpc[BASE].view(adapter, "quoteMessage(bytes,uint256,address)",
                                             ["bytes", "uint256", "address"], [b"\x00" * (200 + 96 * len(gauges)), gas, self.me],
                                             ["uint256"])
            if delta > 0 and (c == BASE or self.cross):
                cgas, cval = (0, 0) if c == BASE else (300_000, value)
                chain_d.append([c, delta, cgas, cval])
                total += cval
            gauge_d.append([c, gas, value, gauges])
            total += value
            say(f"Alloco su {NAMES[c]}: " + (", ".join(f"{g[:10]}… {a / 1e18:,.0f}" for g, a, _ in gauges)
                                              or "niente (il potere torna alla posizione)"))
        if not gauge_d:
            say("Niente da allocare.")
            return
        if total / 1e18 > self.max_msg_eth:
            say(f"Messaggi tra reti per {total / 1e18:.5f} ETH, sopra MAX_MESSAGE_FEE_ETH: non alloco.")
            return
        # the rewards are claimed when the allocation changes, right before it
        self.claim(tid, pos)
        data = cd(SIG["allocate"], ["uint256", CHAIN_DISP, GAUGE_DISP, "address"], [tid, chain_d, gauge_d, self.me])
        self.tx(BASE, VOTER, data, total, "allocazione")

    # ---- converting and sending -------------------------------------------------------------------------------
    def balance(self, c, token):
        b, = self.rpc[c].view(token, "balanceOf(address)", ["address"], [self.me], ["uint256"])
        return b

    def kyber(self, c, token, amount):
        slug = KYBER[c]
        q = urllib.request.Request(f"https://aggregator-api.kyberswap.com/{slug}/api/v1/routes?tokenIn={token}"
                                   f"&tokenOut={USDC[c]}&amountIn={amount}", headers={"x-client-id": "aero-agent",
                                                                                      "User-Agent": "aero-agent"})
        with urllib.request.urlopen(q, timeout=30) as r:
            route = json.load(r)["data"]
        summ = route["routeSummary"]
        usd = float(summ.get("amountInUsd") or 0)
        if usd < self.min_swap:
            return None, usd
        body = json.dumps({"routeSummary": summ, "sender": self.me, "recipient": self.main,
                           "slippageTolerance": self.slip_bps}).encode()
        b = urllib.request.Request(f"https://aggregator-api.kyberswap.com/{slug}/api/v1/route/build", data=body,
                                   headers={"Content-Type": "application/json", "x-client-id": "aero-agent",
                                            "User-Agent": "aero-agent"})
        with urllib.request.urlopen(b, timeout=30) as r:
            built = json.load(r)["data"]
        if built["routerAddress"].lower() != KYBER_ROUTER:
            raise RuntimeError(f"router KyberSwap inatteso {built['routerAddress']}")
        return built, usd

    def convert(self):
        for cs, tokens in list(self.state["tokens"].items()):
            c = int(cs)
            if c not in self.rpc:
                continue
            for t in tokens:
                try:
                    amt = self.balance(c, t)
                except (ConnectionError, Revert):
                    continue
                if amt == 0:
                    continue
                if c in KYBER and t == USDC[c]:
                    if amt >= 1_000_000:
                        self.tx(c, t, cd(SIG["transfer"], ["address", "uint256"], [self.main, amt]), 0,
                                f"{amt / 1e6:,.2f} USDC al wallet principale")
                    continue
                if c in KYBER:
                    try:
                        built, usd = self.kyber(c, t, amt)
                    except (urllib.error.URLError, KeyError, ValueError, RuntimeError) as e:
                        say(f"{NAMES[c]} {t}: nessuno scambio ({e})")
                        continue
                    if not built:
                        continue
                    allow, = self.rpc[c].view(t, "allowance(address,address)", ["address", "address"],
                                              [self.me, KYBER_ROUTER], ["uint256"])
                    if allow < amt:
                        self.tx(c, t, cd(SIG["approve"], ["address", "uint256"], [KYBER_ROUTER, amt]), 0,
                                f"permesso a KyberSwap per {t[:10]}…")
                    self.tx(c, KYBER_ROUTER, built["data"], int(built.get("transactionValue") or 0),
                            f"scambio ${usd:,.2f} in USDC verso il wallet principale")
                elif self.forward_raw:
                    self.tx(c, t, cd(SIG["transfer"], ["address", "uint256"], [self.main, amt]), 0,
                            f"{t[:10]}… al wallet principale così com'è (nessun aggregatore su {NAMES[c]})")

    # ---- transactions -----------------------------------------------------------------------------------------
    def tx(self, c, to, data, value, what):
        r = self.rpc[c]
        call = {"from": self.me, "to": to, "data": data, "value": hex(value)}
        try:
            gas = int(r("eth_estimateGas", [call, "latest"]), 16)
        except Revert as e:
            say(f"{NAMES[c]} {what}: la simulazione rifiuta ({e}). Non invio.")
            return None
        if not self.send_on:
            say(f"[prova] {NAMES[c]} {what}: {to} valore {value / 1e18:.6f}, gas {gas:,}, dati {data[:10]}…")
            return None
        if to.lower() == ESCROW:
            raise RuntimeError("l'agente non tocca mai la posizione sAERO")
        block = r("eth_getBlockByNumber", ["latest", False])
        base_fee = int(block.get("baseFeePerGas") or "0x0", 16)
        try:
            tip = int(r("eth_maxPriorityFeePerGas", []), 16)
        except ConnectionError:
            tip = 1_000_000
        tx = {"chainId": c, "nonce": int(r("eth_getTransactionCount", [self.me, "pending"]), 16), "to": to,
              "data": data, "value": value, "gas": gas * 5 // 4 + 20_000, "maxPriorityFeePerGas": tip,
              "maxFeePerGas": base_fee * 2 + tip, "type": 2}
        signed = self.acct.sign_transaction(tx)
        raw = getattr(signed, "raw_transaction", None) or signed.rawTransaction
        h = r("eth_sendRawTransaction", ["0x" + raw.hex().removeprefix("0x")])
        say(f"{NAMES[c]} {what}: inviata {h}")
        for _ in range(60):
            time.sleep(5)
            rc = r("eth_getTransactionReceipt", [h])
            if rc:
                ok = rc.get("status") == "0x1"
                say(f"{NAMES[c]} {what}: {'confermata' if ok else 'FALLITA'} nel blocco {int(rc['blockNumber'], 16)}")
                return h if ok else None
        say(f"{NAMES[c]} {what}: non ancora confermata, la ricontrollo al prossimo giro")
        return h

    # ---- one run ----------------------------------------------------------------------------------------------
    def run(self, force=False):
        tid = self.token_id()
        pos = self.read(tid)
        say(f"Posizione {tid}: {pos['ap'] / 1e18:,.0f} di potere; reti: " + ", ".join(
            f"{NAMES[c]} {sum(ch['gauges'].values()) / 1e18:,.0f}" for c, ch in pos["chains"].items() if ch["gauges"]))
        if pos["owner"] != self.me:
            say("La posizione non è di questo wallet: solo prova.")
            self.send_on = False
        self.convert()
        ends = self.ends(pos)
        now = time.time()
        ready = {c for c, t in ends.items() if force or t <= now}
        for c, t in sorted(ends.items(), key=lambda x: x[1]):
            if t > now:
                say(f"{NAMES[c]}: cooldown fino alle {time.strftime('%d/%m %H:%M', time.localtime(t))}")
        # each chain moves as soon as its own cooldown is over, and is looked at again every hour while it is free:
        # it changes only if the radar's allocation there changed (the claim goes right before)
        last = self.state.get("moved") or {}
        due = {c for c in ready if now - float(last.get(str(c), 0)) >= RECHECK}
        if not due and not force:
            say("Nessuna rete da guardare adesso: le reti libere sono state controllate nell'ultima ora.")
            self.save()
            return
        try:
            self.allocate(tid, pos, due)
            for c in due:
                last[str(c)] = now
            self.state["moved"] = last
        except RuntimeError as e:
            say(f"Allocazione saltata: {e}")
        self.save()


def load_env():
    env = dict(os.environ)
    f = HERE / ".env"
    if f.exists():
        for line in f.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env.setdefault(k.strip(), v.strip().strip('"'))
    return env


def main():
    ap = argparse.ArgumentParser(description="Aero agent: alloca, riscuote, converte in USDC e invia.")
    ap.add_argument("command", choices=["run"], help="un giro: converte, e a cooldown finito riscuote e rialloca")
    ap.add_argument("--send", action="store_true", help="invia davvero le transazioni (senza: solo prova)")
    ap.add_argument("--cross-chain", action="store_true", help="sposta potere tra reti come dice il radar")
    ap.add_argument("--force", action="store_true", help="riscuote e rialloca anche prima della fine del cooldown")
    a = ap.parse_args()
    Agent(load_env(), a.send, a.cross_chain).run(force=a.force)


if __name__ == "__main__":
    main()
