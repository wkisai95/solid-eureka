# Agente Aero

Gestisce una posizione sAERO come suggerisce il radar, dal tuo server. A ogni giro (cron ogni 15 minuti):

1. converte in USDC quello che il wallet dell'agente ha riscosso (KyberSwap su Base, OP, Arbitrum ed Ethereum) e lo
   manda al tuo wallet principale; sulle reti senza aggregatore (Ink, Robinhood, Elysium, Arc) manda i token così come
   sono (`FORWARD_RAW=0` li tiene);
2. ogni rete si muove appena finisce il suo cooldown, e finché è libera la riguarda ogni ora: se l'allocazione di
   adesso della simulazione del radar (`tracker.json`, posizione «Radar imparato» o «Radar») lì è cambiata, riscuote
   i premi di tutte le reti (una transazione su Base, i messaggi verso le altre reti si pagano in ETH su Base) e
   rialloca quella rete. Le reti ancora in cooldown restano come sono.

Senza `--send` è una prova: stampa ogni transazione che invierebbe. Con `--send` ogni transazione viene prima simulata
dal wallet dell'agente e parte solo se la simulazione passa. L'agente non tocca mai la posizione sAERO (niente
trasferimenti né permessi su di essa) e manda soldi solo a `MAIN_WALLET`.

Spostare potere tra reti passa per messaggi tra catene che da qui non si possono controllare prima: lo fa solo con
`--cross-chain`. Senza, ogni rete tiene il suo potere e l'agente segue il radar dentro ogni rete.

## Installazione

```
git clone https://github.com/wkisai95/solid-eureka.git && cd solid-eureka
python3 -m venv .venv && . .venv/bin/activate
pip install -r agent/requirements.txt
cp agent/.env.example agent/.env      # e compilalo
mkdir -p ~/.aero-agent && chmod 700 ~/.aero-agent
# la chiave del wallet dell'agente in ~/.aero-agent/key, poi: chmod 600 ~/.aero-agent/key
```

Il wallet dell'agente deve essere nuovo e servire solo a questo. Gli servono la posizione sAERO, un po' di ETH su Base
(gas e messaggi tra reti) e un po' di gas nativo sulle reti dove scambia o invia. Chi ha la chiave ha la posizione:
tieni il server aggiornato e la chiave solo lì.

## Uso

```
python -m agent.aero_agent run                 # prova: cosa farebbe adesso
python -m agent.aero_agent run --send          # lo fa
python -m agent.aero_agent run --send --cross-chain   # anche gli spostamenti tra reti
```

Cron, ogni 15 minuti:

```
*/15 * * * * cd /percorso/solid-eureka && .venv/bin/python -m agent.aero_agent run --send >> ~/.aero-agent/log.txt 2>&1
```

Prima di `--send`, falla girare in prova almeno fino a una fine del cooldown e controlla nel log riscossioni, allocazione
e scambi. Lo stato (i token riscossi da convertire) è in `~/.aero-agent/state.json`.

## Da sapere

- L'allocazione arriva dai dati pubblici del monitor: se hanno più di 2 ore, l'agente non rialloca.
- Le quote del radar sono di una posizione da 381.000 sAERO: l'agente le porta al potere vero della sua posizione.
- Aero permette anche di nominare un operatore per rete (`setOperator`): la posizione resterebbe nel tuo wallet e
  l'agente potrebbe allocare e riscuotere senza poterla spostare. Questa versione non lo usa ancora.
