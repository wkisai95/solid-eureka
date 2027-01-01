# Monitor sAERO

> Dal 30 dicembre 2026 la pagina principale è l'**Allocatore** ([README](../README.md)), che ha un calcolo nuovo e non
> usa più il Radar descritto qui sotto. Questa pagina resta su
> [`monitor.html`](https://wkisai95.github.io/solid-eureka/monitor.html) (dall'Allocatore: «apri il Monitor», in
> fondo a «Verifica») con l'APR ora per ora di tutte le pool e le allocazioni monitorate; i tuoi sAERO e le posizioni di
> liquidità ora si vedono anche nell'Allocatore, con gli stessi conti. Il monitor raccoglie i dati per
> tutte e due. Il Radar e la sua simulazione continuano a girare, nascosti, solo per il confronto.

Monitor di Aero che gira da solo su GitHub Actions ogni 5 minuti circa, su tutte le chain dove gira Aero:
Base, OP Mainnet, Ethereum, Arbitrum, Ink, Robinhood Chain, Arc ed Elysium (la L2 di Hyperliquid, chain 99901,
mainnet dal 9 novembre 2026; gas in HYPE, blocchi di circa 0,1–0,2 secondi).

Ogni giro:

- legge da ogni chain gli eventi del LeafVoter di Aero (allocazioni delle posizioni sAERO, cooldown, nuovi gauge),
  le fee girate agli allocatori e i programmi di incentivi; le chain si leggono in parallelo e una chain che non
  risponde non blocca le altre. Su Base l'ora di ogni evento viene dal ritmo dei blocchi (uno ogni 2 secondi, uno
  ogni 200 ms dall'aggiornamento Denim del 5 novembre 2026, blocco 53.556.127), controllato a ogni giro sull'ultimo
  blocco letto: se non torna più, il monitor prende gli orari dalla chain e lo scrive nel log;
  ogni chain si legge qualche secondo dietro la punta (6 secondi al ritmo dei suoi blocchi: 30 blocchi su Base
  dopo Denim, 2 su Ethereum, una quarantina su Elysium), perché un nodo un po' indietro rispetto a un altro
  risponderebbe con eventi mancanti senza segnalare errori;
- legge l'allocazione totale di ogni pool e com'era 1, 6 e 24 ore fa;
- una volta all'ora chiede a KyberSwap e Velora una quotazione da $1.000 e $10.000 sui pool più allocati e misura
  quanta parte passa dal pool Aero (quota di routing);
- calcola il calendario dei cooldown: quante sAERO escono dal cooldown ora per ora e da quali pool;
- una volta all'ora registra il volume e la liquidità di ogni pool Aero, il volume della stessa coppia su tutti i DEX
  della chain (DexScreener, più i 20 pool più grandi di ogni chain da GeckoTerminal) e il volume DEX di ogni chain
  con la parte di Aero (DefiLlama), quindi la quota di Aero per coppia e per chain; lo storico (orario per qualche
  giorno, poi giornaliero per 4 mesi) serve a costruire più avanti una vera previsione;
- pubblica i dati sul ramo `data` e manda le notifiche sull'app **ntfy**.

## Radar

Nascosto dalla pagina (la riga in fondo lo rimostra). Il **Radar sAERO** è la vecchia app, con i dati on-chain del monitor su tutte le chain:
inserisci la tua Allocation Power e il radar divide il 100% tra i pool tenendo conto di quanto la tua allocazione
diluisce ogni pool. Tutte le opzioni della vecchia app:

| Opzione | Cosa fa |
|---|---|
| Allocation Power, prezzo AERO | La tua posizione (resta solo sul dispositivo); il prezzo serve solo per l'APR |
| Calcola sull'APR (48 ore) | La finestra su cui stimare quanto renderà ogni pool: le ultime 48 ore, o le ultime 24, 12, 6 ore o l'ultima ora, con le fee misurate sul gauge in quelle ore portate a 48 ore più gli incentivi programmati; con una finestra corta trend e taglio dei picchi sono spenti |
| Correggi per il giorno della settimana | Porta le fee della finestra ai giorni delle prossime 48 ore con le tendenze di ogni pool (vedi «Tendenze fee»), tra 0,6× e 1,6×; spento di default |
| Sconta le fee fatte in poche ore (acceso) | Se una parte grande delle fee di 48 ore viene dalle 6 ore migliori di fila (`fees_pk6`), il radar ne conta meno: tutte fino al 15%, poi a scendere fino al 45% da metà in su. I pool scelti con un quarto o più delle fee in 6 ore hanno reso molto meno della stima (la metà sopra la metà), quelli regolari quanto la stima. Ora per ora dall'11 al 15/12 le scelte hanno reso il 6% in più a 349.000 voti, l'11% a 30.000, il 3% a 1 milione |
| Fee al massimo come la media di 7 giorni (acceso) | Di ogni pool conta al massimo le sue fee medie degli ultimi 7 giorni per 48 ore (dal primo giorno di fee, per un pool più giovane; nulla sotto i 3 giorni), in ogni finestra e nella «Best choice»: un picco di fee dura di rado. Gli incentivi programmati restano interi. Sullo storico, contando solo i dati che esistevano al momento di ogni scelta, ha reso fino al 14% in più delle 48 ore secondo il periodo e la dimensione (in un periodo, a 1 milione di voti, l'1% in meno); la simulazione lo segue come la pagina |
| Peso del trend fee | Corregge le fee delle ultime 48 ore della loro variazione rispetto alle 48 prima |
| Concorrenza attesa | Nessun pool rende più del multiplo scelto della media del mercato (o «voti fermi») |
| Prevedi il comportamento degli altri allocatori | Divide le fee di ogni pool con almeno 30.000 voti per i voti che avrà in media nelle 47 ore del cooldown, previsti posizione per posizione (vedi «Altri allocatori»); su quei pool sostituisce la concorrenza attesa. Non cambia nulla finché la previsione non batte «voti fermi» sull'ultima settimana |
| Taglia i picchi di volume | Nei pool le cui fee sono salite più del mercato oltre la tolleranza conta le fee delle 48 ore prima, mosse come il mercato; gli incentivi programmati restano |
| APR 1, 6, 12, 18, 24 ore (pool suggeriti) | APR con la tua quota, dalle fee per dollaro scambiato delle ultime 48 ore applicate al volume orario di DexScreener, più gli incentivi; avviso se un'ora fa almeno il 25% del volume delle 24 ore o le ultime 6 ore almeno il 55%. L'ora è l'ultima fotografia oraria del volume: è la finestra più rumorosa e il filtro dell'APR instabile non la usa |
| Cerca un pool | Sopra l'allocazione suggerita: ogni pool del radar che corrisponde (token, coppia, rete o tipo) con voti e variazione in 6 ore, rewards, APR per voto a 1, 6, 12, 18, 24 e 48 ore (con la tua quota se è suggerito), se il radar lo suggerisce o perché no, la quota dell'Autopilot e i picchi; ✕ lo esclude, ↺ lo riprende |
| Scarta i pool con APR instabile (acceso) | Scarta i pool in cui l'APR di 6, 12, 18 o 24 ore è oltre lo scarto (2 = più del doppio o meno della metà) da quello delle 48 ore mosso come il mercato; i pool senza volume orario restano, con una nota |
| Nota «Voti in uscita» (pool suggeriti) | Se nelle ultime 6 ore sono usciti voti dal pool e, già al netto dei tuoi, a parità di rewards il rendimento atteso supera di almeno il 5% quello che ha reso ogni voto nelle 6 ore: voti usciti, quota del totale e aumento atteso |
| Posizioni da riallocare (con l'indirizzo in «I tuoi sAERO») | Le posizioni spuntate escono dai loro pool quando le sposti: il radar toglie i loro voti attuali e valuta quei pool con l'APR senza di te; usa la loro Allocation Power. Sotto i suggeriti: i pool da cui esci, con l'APR senza i tuoi voti e il motivo per cui non sono scelti |
| Minimo e massimo per pool | Quota minima e massima di ogni pool, in percentuale. Sopra il 10% il radar dice quanto stimerebbe con il 10%: sullo storico dal 17/11 al 15/12 un minimo del 34% ha incassato il 12% in meno del 10% con 349.000 voti e il 15% in meno con 1 milione, perché con pochi pool i tuoi voti diluiscono di più quelli scelti |
| Stime corrette | Ogni guadagno stimato del radar (totale, pool, «Monitora», allocazione salvata) è moltiplicato per quanto le allocazioni del radar hanno davvero incassato della loro stima: le allocazioni della simulazione chiuse negli ultimi 14 giorni con il metodo attuale (almeno 96), prima di allora lo storico (70%). Le stime dei pool con l'APR più alto vanno alte perché sono i migliori tra tanti numeri rumorosi e attirano voti. La scelta non cambia |
| Reti, pool e ricerche scartati | Le reti spente, i pool senza spunta e le ricerche salvate restano fuori |
| Solo pool bluechip (spento) | Per i periodi a basso volume: il radar alloca solo sui pool con due token principali, ETH e le sue versioni in staking (WETH, wstETH, stETH, cbETH, rETH, weETH), BTC (WBTC, cbBTC, tBTC, LBTC, BTCB) o stablecoin in dollari o euro (USDC, USDT, USDT0, DAI, USDS, USDe, GHO, PYUSD, frxUSD, crvUSD, RLUSD, USDG, LUSD, EURC, EURe); AERO no. Ogni token è confermato dal prezzo (dollaro 0,97-1,03 $, euro 1,00-1,35 $, ETH 0,97-1,35 ETH, BTC 0,95-1,05 BTC), così un token che prende solo il nome non passa (`monitor/bluechip.py`, `blue` nei pool di `latest.json`). Sotto l'interruttore: le fee di tutti i pool nelle ultime 48 ore rispetto alla loro media di 7 giorni (sotto l'80%: periodo a basso volume) e lo stesso per i bluechip. Sullo storico dal 2/11 al 27/12/2026, giorno per giorno con 381.000 voti, nei 10 giorni a basso volume l'allocazione solo bluechip ha incassato il 95% della sua stima contro l'83% di quella su tutti i pool, ma il 13% in meno in totale (meglio in 4 giorni su 10), il 7% in meno negli altri giorni; dal 25 al 27/12 il 9% in più. Le loro fee non calano meno delle altre: nei 13 giorni sotto l'80% della media dei 7 precedenti sono scese del 37% rispetto a quella media, quelle degli altri pool del 32%. La ricerca «bluechip» li trova tutti |
| Colonne AERO/fee e Protocollo, ordina per «Più AERO per $ di fee» o «Più voti del protocollo» | AERO/fee: gli AERO al giorno che il pool dà alle sue LP, al prezzo di adesso, diviso le sue fee al giorno (48 ore). Ogni voto manda alla gauge 0,00107 AERO al giorno (la stessa quota su ogni rete), fino al cap che un operatore riscrive seguendo le fee («al cap»: altri voti non aggiungono AERO; l'eccedenza non viene emessa). Chi vota prende fee e incentivi, gli AERO vanno alle LP: più AERO per $ di fee vuol dire più voti per $ di fee, cioè meno per ogni voto (sotto il cap è esattamente l'inverso dell'APR). Protocollo: la quota dei voti dei relay Autopilot Internal (Aerodrome Foundation, Public Goods Fund e gli altri del protocollo, circa 504 milioni di voti su 1.079 il 29/12); la ricerca «protocollo» trova i pool dove superano la metà, anche nelle ricerche scartate della simulazione (`em`, `emf`, `capd`, `prot` nei pool di `latest.json`). Il 29/12, sui pool con almeno $50 di fee in 48 ore: dove il protocollo ha più della metà dei voti (70 pool) APR delle fee 15,9% e AERO/fee 2,2×, dove non vota (92) 20,2% e 1,6×. Sullo storico non rendono di più. Nelle 48 ore dopo (finestre dal 23 al 29/12), a parità di APR stimato, i pool con il protocollo sopra la metà hanno reso meno (per esempio 25-30% stimato: 18,6% contro 20,0%), ma senza le azioni tokenizzate, ferme per le feste, quasi uguale (20,5% contro 20,6%). Nella settimana dopo (partenze dal 2/11 al 21/12) il terzo dei pool con più voti per $ di fee ha avuto fee +5% (mediana) e quello con meno −25%, ma ha reso 0,198 $ al giorno ogni 1000 voti contro 0,292. Per questo il radar le mostra e non le usa per scegliere |

Ci sono anche «Usa questa allocazione» con il confronto tra fee attese ed effettive, il cooldown di 47 ore, la
media del mercato e la tabella dei pool con ricerca e ordinamento.

### Le 10 posizioni più grandi

A ogni giro il monitor legge l'Allocation Power di 1.500 posizioni (tutte in circa 14 giri) e aggiorna le 40 più
grandi e le 40 più allocate: numero, AERO in stake, lock, quota di tutti i voti, proprietario, cooldown, pool e
ultima allocazione. La **Aerodrome Foundation** non ha una posizione sua: il 24 ottobre ha depositato le sue nel relay
«Autopilot Internal 004» (#10426), lo dicono la [pagina security della documentazione di
Aerodrome](https://github.com/aerodrome-finance/docs/blob/main/content/security.mdx) (multisig «Aerodrome Foundation
and Incentives», `0xBDE0…EA5a`) e i depositi sulla chain. I nomi degli indirizzi noti sono in `config.json`
(`labels`).

**Carica queste opzioni nella simulazione** manda le opzioni al monitor (avvia un giro con il token GitHub della
pagina): da quel giro in poi la simulazione le segue. Restano valide finché non ne carichi altre
e sono in `tracker.json` (`options`).

## I tuoi sAERO

In cima alla pagina scrivi l'indirizzo del tuo wallet: resta solo sul dispositivo. La pagina legge da Base quali sAERO
possiede (numero, AERO in stake, scadenza o perpetuo, Allocation Power, da quando è tuo) e prende dal monitor:

- **allocazione** di ogni posizione su ogni rete, con la quota del pool e l'APR che il radar dà al pool (fee delle
  ultime 48 ore con i voti di adesso); sotto, quanto ha reso ogni voto della posizione dall'allocazione di adesso,
  con la stessa misura, per confrontarli;
- **cooldown** di ogni rete;
- **APR reale**: a ogni giro il monitor divide le fee e gli incentivi di ogni pool tra tutte le posizioni
  allocate, in proporzione al peso dei loro voti, come fa il rewards manager del pool: uno stake perpetuo pesa quanto
  alloca, gli altri l'allocazione per il tempo che manca alla fine dello stake diviso 4 anni, e il peso scende fino
  a zero alla scadenza. Il monitor legge il peso di ogni posizione in ogni pool (`balanceOfNFTAt` adesso e un'ora
  dopo: peso e calo) quando alloca, e lo rilegge ogni settimana. Prima del 28/12/2026 divideva per l'allocazione:
  la somma delle allocazioni supera i voti del pool (fino al doppio in qualche pool), e così agli stake perpetui
  toccava meno del dovuto (circa il 4% in meno su BNKR/WETH) e agli altri di più. Il contratto di Aero accredita le fee ai voti allocati mentre maturano
  (ogni cambio di allocazione nel pool accredita prima quanto il gauge ha in sospeso fino a lì), ma le fee passano al
  contratto (FeesCollected) solo quando qualcuno fa claim: su un pool tranquillo anche giorni dopo, tutte insieme.
  Per questo il monitor le misura sul gauge a ogni giro: le fee in sospeso adesso (`pendingFees()`), meno quelle del
  giro prima, più quelle raccolte nel frattempo. Da qui gli incassi dell'ultima ora, delle ultime 6, 12 e 24 ore
  (secchi orari), degli ultimi 7 giorni, per pool
  e per giorno. L'APR è calcolato sul valore degli AERO in stake al prezzo attuale.
  Accanto a ogni APR c'è il multiplo della resa di mercato: quanto ha reso ogni voto allocato della posizione
  rispetto alla media di tutti i voti allocati nella stessa finestra (×1 = come il mercato).
- **maturato dall'ultima allocazione**: nella scheda di ogni posizione scrivi quanto mostra l'app di Aero; il tempo
  è quello passato dall'ultima allocazione della posizione (l'ora la esporta il monitor) al momento in cui premi
  Calcola. L'APR, i dollari al giorno e il multiplo del mercato si calcolano subito, senza aspettare i dati del
  monitor, e accanto c'è quanto stima il monitor dalla stessa allocazione (fino a 4 giorni). Il dato resta solo su
  questo dispositivo e si cancella da solo quando la posizione rialloca;
- **in classifica**: dove stanno i tuoi voti tra le posizioni con più di 100k e con più di 10k sAERO allocati
  (Autopilot compreso), per quanto ha reso ogni voto allocato nelle ultime 24 ore e negli ultimi 7 giorni: posto,
  quota delle posizioni che fai meglio, il tuo APR per voto, quello a metà classifica e la soglia del primo 10%. Se
  la tua posizione è più piccola della soglia, dice in che posto sarebbe. Contano le posizioni che incassano o sono
  allocate da almeno metà del periodo; il monitor le mette in `positions.json` (`peers`).

Il primo giro ricostruisce gli ultimi 7 giorni dalle fee già raccolte, solo per le ore in cui ogni posizione aveva già
l'allocazione di adesso. I numeri sono una stima dai dati pubblici, non i claim effettivi del contratto.

Fino al 9 novembre 2026 le fee venivano dai trasferimenti (FeesCollected) e, dove c'era il volume orario, da una
stima volume × fee per dollaro scambiato: sui pool dove si fa claim di rado un solo trasferimento portava fee di
giorni, gonfiando o azzerando le 48 ore e la stima. Al passaggio il monitor ha letto le fee in sospeso di ogni gauge
a ogni ora delle 48 ore prima, dove gli endpoint conservano lo stato vecchio, e ha rifatto con le fee misurate le
ultime 24 ore orarie delle posizioni che non hanno cambiato allocazione; dove lo stato vecchio non c'è, le ore prima
del passaggio restano sui trasferimenti finché escono dalle 48 ore e la variazione delle fee riparte da zero.

## Le tue posizioni di liquidità

Sotto «I tuoi sAERO» la pagina segue le posizioni di liquidità su Aero, nelle pool concentrate (CL) e nelle basic
(volatile e stable), nel wallet o messe nel gauge, su tutte le reti. Prende l'indirizzo di «I tuoi sAERO» (o altri, separati da uno spazio) e lo tiene
solo sul dispositivo: chiede direttamente ai nodi pubblici delle chain e, per i prezzi, a DefiLlama e GeckoTerminal, mai al
monitor. Il monitor scrive in `lp.json` solo dati pubblici: i position manager (letti da `nft()` di ogni gauge: su
ogni rete sono due), i gauge, le pool con token, decimali e prezzo di adesso (`slot0`), le pool basic con il loro gauge, i prezzi dei
token, gli RPC pubblici e l'explorer di ogni rete, la pool AERO più liquida di Base (`monitor/lp.py`).

- **Quando legge**: la prima volta, e poi solo con «Aggiorna». Quello che ha trovato resta sul dispositivo (`radar-lp-seen`):
  riaprendo si rivede subito, senza nessuna domanda ai nodi. Se una rete non risponde restano le sue pool di prima, e la
  pagina lo dice.
- **Quali posizioni**: a ogni lettura guarda tutte le pool di Aero, sulle reti
  dove il wallet ha fatto almeno una transazione: le posizioni nel wallet (`balanceOf`, `tokenOfOwnerByIndex` del position
  manager), quelle nel gauge (`stakedValues` di ogni gauge) e le pool basic dove ha LP. Quelle già chiuse vengono dalla
  storia. Una posizione nuova compare alla lettura dopo, non c'è niente da cercare.
- **Nodi**: quelli pubblici di `lp.json`. Ognuno rifiuta qualcosa a una pagina (tutto, lo stato passato, un metodo, i gruppi
  grandi, troppe domande), quindi la pagina passa al successivo quando uno rifiuta o ci mette più di due secondi e mezzo, e
  ricorda chi non fa che cosa. Le reti compaiono mano a mano che rispondono.
- **Pool basic**: la posizione è l'LP dell'indirizzo, nel wallet (`balanceOf` della pool) e nel gauge (`balanceOf`
  del gauge), con la sua quota delle riserve (`metadata`, `totalSupply`). Entra LP quando arriva nel wallet da
  chiunque tranne il gauge, o quando qualcun altro lo mette nel gauge per l'indirizzo (uno zap: `Deposit` con
  chiamante diverso); esce allo stesso modo. I token di ogni entrata e uscita vengono dal Mint o dal Burn della
  pool nella stessa transazione (dalla ricevuta), in proporzione se l'LP dell'indirizzo ne è solo una parte. Fee
  incassate dall'evento Claim della pool e da incassare con `pendingFees`; emissioni come per le CL (`earned` del
  gauge conta anche quelle rimandate). L'LP che in una transazione passa solo dal router, dal wallet al gauge o al
  contrario, non è un movimento.
- **Storia**: tutte le transazioni che il wallet ha mandato da quando c'è Aero, una volta sola. Si leggono dal loro numero
  progressivo (`eth_getTransactionBySenderAndNonce`, che alcuni nodi pubblici di Base, OP ed Ethereum danno); dove
  nessun nodo lo fa, dall'elenco dell'explorer; se nemmeno quello risponde, cercando sui nodi con lo stato passato i blocchi
  dove quel numero sale. Le ricevute dicono depositi, prelievi e incassi di ogni posizione (eventi del position manager),
  emissioni pagate o rimandate (gauge), Mint e Burn delle pool basic. Le posizioni di altri che si muovono nella stessa
  transazione (un vault) non contano. Resta sul dispositivo, e la volta dopo si legge solo il nuovo. Se depositi meno
  prelievi non fanno la liquidità di adesso, l'ha mossa qualcun altro per conto del wallet (un'app che manda le transazioni
  al posto suo, un wallet che è uno smart contract): allora la pagina cerca sui nodi con lo stato passato i blocchi dove i conti
  della posizione sono cambiati, nel gauge e nel position manager, e legge quelli. Se non basta lo dice, e di quella posizione dà
  solo il valore. Dal 2026 l'explorer gratuito di Base non basta più, e gli intervalli di blocchi che i
  nodi accettano in `eth_getLogs` lì coprono meno di tre ore: per questo non si cercano più gli eventi uno per uno.
- **Prezzi**: ogni movimento vale al prezzo del suo momento, da DefiLlama; se manca, dalle candele orarie di GeckoTerminal
  della pool stessa (le emissioni da quelle della pool AERO), poi dal prezzo della pool ricavato dal movimento stesso con
  lo stablecoin a 1 dollaro. Un movimento senza nessuno di questi prende il prezzo di oggi ed è segnato.
- **Che cosa conta**: nei totali le pool con la spunta. All'inizio sono quelle dove il wallet ha qualcosa adesso; le scelte
  diverse restano sul dispositivo (`radar-lp-pick`), e valgono anche nella pagina principale. La storia di ogni posizione è divisa dove non
  restava più niente (`LPX.stretches`): l'ultima parte, se è aperta, è quella attiva, e quello che c'era prima va tra le
  «Pool chiuse» con i suoi conti, come le posizioni chiuse del tutto. Un incasso dopo la chiusura è della parte chiusa.
  Con la spunta su tutte e due le parti di una pool i conti si rifanno insieme, così quello che è passato dall'una all'altra
  entro 48 ore è messo una volta sola.
- **Messo**: i depositi ai prezzi del loro momento. Non sono soldi nuovi, fino a quanto è uscito dalla stessa pool
  nelle 48 ore prima: prima il capitale ritirato da un'altra tua posizione della pool (un cambio di range, «spostati»),
  poi i rewards (emissioni e fee, «reinvestiti»). Un reward reinvestito resta un deposito: dal suo momento segue il
  prezzo della pool, e così entra nel profitto.
- **Impermanent loss**: il valore di adesso meno quello che avresti tenendo i token messi (al netto di quelli
  ritirati) ai prezzi di adesso. **Prezzi dei token**: quanto hanno guadagnato o perso quei token tenuti.
- **Profitto senza rewards** = valore di adesso + ritirato − messo (cioè impermanent loss + prezzi dei token).
  **Rewards**: emissioni AERO pagate o rimandate al prezzo del loro momento più quelle da incassare
  (`earned`), fee di trading incassate (quanto il Collect supera il capitale ritirato) più quelle da incassare
  (`collect` simulato dal proprietario). **Profitto con rewards** = profitto senza rewards + rewards, e la sua
  percentuale su quanto hai messo.

## Tendenze fee

Non sono più una sezione della pagina, ma il radar le usa. Per ogni pool con almeno 50.000 voti (i 160 più votati) il monitor legge da GeckoTerminal le candele orarie delle
ultime sei settimane circa: volume e prezzo. Le fee seguono il volume, quindi la forma settimanale del volume è
quella delle fee; le fee misurate sul gauge vengono tenute giorno per giorno e dicono quanto vale un giorno tipico
in dollari. Dieci pool a ogni giro (limite dell'API gratuita), ognuno riletto due volte al giorno.

- **Per giorno della settimana** (UTC): il giorno tipico di ogni giorno rispetto al giorno medio del pool (1,0×).
  I giorni eccezionali contano al massimo 3 volte la mediana, così un evento non passa per un'abitudine.
- **Fasce di sei ore**: 28 blocchi della settimana, dai soli giorni normali. Con questi la pagina confronta le
  prossime 48 ore con le ore su cui è misurato un APR.
- **Eventi (catalyst)**: i giorni con almeno 2,5 volte il volume mediano del pool, con il movimento del prezzo, se
  si è mosso tutto il mercato (almeno un quarto dei pool in picco, o volume totale 1,6 volte il solito; con le
  variazioni di ETH e BTC) o solo quel pool, e se in quei giorni è partito un programma di incentivi.
- **Radar, «Correggi per il giorno della settimana»** (spento di default): porta le fee della finestra scelta ai
  giorni delle prossime 48 ore (tra 0,6× e 1,6×), per i pool con almeno 14 giorni di storia.

- **Backtest delle previsioni**: sulla storia oraria di ogni pool il monitor rifà, ogni sei ore, undici previsioni
  delle 48 ore successive (ultime 6, 12, 24, 48, 96 ore, mediana di quattro giorni, medie pesate, combinazioni),
  ognuna anche corretta per il giorno della settimana con le sole fasce note fino a quel momento, e misura di quanto
  sbagliano (errore tipico: media di |ln(previsto/reale)|). Nel radar, «Previsione più affidabile (backtest)» usa
  quella che sbaglia meno, applicata alle fee misurate ora per ora e ripulita dal suo scarto medio; per ogni pool
  suggerito mostra di quanto ha sbagliato su quel pool. Una rete misurata da meno di quattro giorni usa la migliore
  tra le previsioni che leggono solo 48 ore.

- **Verifica dal vivo**: ogni sei ore il monitor salva tutte le previsioni di ogni pool e 48 ore dopo le confronta
  con le fee misurate. Queste verifiche contano il triplo dei campioni del backtest nella scelta del metodo, e
  danno a ogni pool il suo scarto (quanto la previsione tende a stare sopra o sotto), tolto dalla previsione man
  mano che le verifiche crescono. Tiene anche quanto si sono mossi i voti del pool in quelle 48 ore.

## Best choice (probably)

Un'unica voce del radar («Calcola sull'APR») che mette insieme tutto quello che il monitor sa sulle prossime 48 ore
(`monitor/bestchoice.py`):

- **Fee**: un modello unico per tutti i pool, sulla loro storia oraria di quattro settimane. Parte da una previsione
  base (media pesata sulle ultime 24 ore) e la corregge con: le finestre del pool (6, 48, 96 ore, mediana di quattro
  giorni), le abitudini per giorno e ora del pool e del mercato, la direzione del mercato, la volatilità dei prezzi
  del pool e del mercato. È stimato sui primi due terzi della storia e giudicato sull'ultimo terzo, che non ha mai
  visto: viene usato solo se lì batte la previsione semplice, altrimenti vale quella. Si ristima ogni sei ore e le
  sue previsioni entrano nella verifica dal vivo.
- **Voti**: un secondo modello, sugli otto giorni di voti orari, prevede come cambia la quota di voti di un pool in
  48 ore dal suo APR rispetto al mercato e dai voti dell'ultimo giorno. Stessa regola: usato solo se batte «i voti
  restano fermi» sui dati mai visti. «Concorrenza attesa» resta attiva.
- **Calendario macro** (`monitor/macro.py`): decisioni della Fed sui tassi, inflazione (CPI) e lavoro (payrolls)
  dai calendari ufficiali fino a fine 2027 (da allungare in `macro.py` quando escono i nuovi), più gli eventi USA
  ad alto impatto della settimana dal feed gratuito di ForexFactory quando risponde. Il numero di eventi nelle 48
  ore è un segnale del modello delle fee.
- **Movimenti di allocazione**: il modello dei voti legge anche i voti delle ultime 6 ore e, da quando ne esiste una
  settimana di registrazioni (una ogni sei ore), la quota di voti del pool che le posizioni attive possono già
  spostare. Sotto ogni pool suggerito: voti entrati o usciti in 6 e 24 ore e quota già libera.
- **Calendario**: nei giorni di chiusura della borsa USA (festività NYSE 2026-2027) i pool di azioni tokenizzate
  contano come di sabato.
- **Scelta prudente**: ogni pool è scelto con la parte di fee divisa per la radice del suo errore tipico (gli
  incentivi programmati contano per intero) e al massimo il 40% dei voti per pool. L'incasso mostrato resta la
  previsione piena, non quella ridotta.

Sotto la voce la pagina dice, con i numeri dell'ultima stima, quali dei due modelli sono in uso.

## Altri allocatori

Le tue rewards in un pool dipendono dai voti che avrà durante le 47 ore in cui i tuoi sono fermi. L'interruttore
«Prevedi il comportamento degli altri allocatori» del radar li prevede (`monitor/others.py`):

- **Storico**: ogni allocazione di ogni posizione su ogni rete (l'evento GaugesAllocated del LeafVoter) resta 35
  giorni. Quelle nuove arrivano a ogni giro; le più vecchie il monitor le legge una volta dalla storia di ogni rete,
  qualche finestra di blocchi per giro, fino a completarla (la previsione parte quando c'è Base; una rete ancora
  incompleta resta fuori). Una deallocazione è un'allocazione verso un indirizzo segnaposto
  (`0x2e67…6902`) seguita da Deallocated: tolto il segnaposto, l'allocazione di una posizione su una rete è quella
  del suo ultimo evento, e così lo storico ridà le allocazioni lette dal monitor per il 99,9% delle posizioni.
  Gli eventi di una posizione entro tre ore sono una sola decisione; un'allocazione che tiene pool e pesi (entro il
  2%) non è una decisione.
- **Quando si muove una posizione**: dopo una decisione non può muoversi per il cooldown. La probabilità di muoversi,
  ora per ora dalla fine del cooldown, è stimata per nove gruppi: tre taglie (sotto 10.000 voti, fino a un milione,
  oltre) per tre abitudini (nessuna decisione dopo la prima; «puntuali», di solito entro 3 ore dalla fine del
  cooldown; le altre), pesando i voti fino a 5 milioni per posizione. L'abitudine si ripete: chi si è mosso entro
  3 ore lo rifà la volta dopo una volta su due, gli altri una su quattro. La quota di voti che una posizione sposta è
  la sua media, verso quella del gruppo finché si è mossa poche volte.
- **Previsione**: per ogni pool con almeno 30.000 voti la quota dei voti che probabilmente uscirà nelle 47 ore (media
  delle ore), l'APR delle ultime 48 ore rispetto al mercato (sopra e sotto separati) e i voti entrati nelle ultime 6
  ore. Una regressione robusta li trasforma nei voti medi delle 47 ore rispetto a oggi, al netto del pool tipico.
  È tarata su quello che è successo dopo ogni momento dello storico (uno ogni sei ore, ognuno con le abitudini
  stimate su quello che c'era prima), con peso cinque volte maggiore sui 20 pool con l'APR più alto: sono quelli
  tra cui sceglie un'allocazione.
- **Verifica**: l'ultima settimana resta fuori dalla taratura. Lì il monitor confronta l'errore sui voti dei 5 pool
  con l'APR più alto e quanto hanno reso davvero i 3, 5 e 10 pool con l'APR più alto contati con i voti previsti
  invece di quelli di oggi. L'interruttore usa la previsione solo se lì ha battuto «voti fermi». Sullo storico dal
  22 ottobre al 21 novembre 2026: i 5 pool con l'APR più alto hanno guadagnato in media il 20% di voti nelle 47 ore
  rispetto al pool tipico; la previsione ha ridotto l'errore sui loro voti dal 58% al 51% e i 3 pool scelti con
  i voti previsti hanno reso 1,44 volte il pool tipico contro 1,36 (meglio in 11 momenti su 28, peggio in 6).
- **I tuoi voti**: quelli che riallochi il radar li toglie già dai pool, quindi la parte di uscita che la previsione
  si aspetta da loro viene rimessa (l'export delle posizioni porta per ognuna la quota di voti che si prevede
  esca).
- **Dati** in `others.json`: voti liberi e in uscita dal cooldown, voti attesi in movimento ora per ora, pool dove
  ne arriveranno e da dove ne usciranno di più, le posizioni che ne sposteranno di più e le probabilità di ogni gruppo.
- **Simulazione**: caricata dal radar, l'opzione vale anche per lei.

## Allocazioni monitorate

Dal 30/12/2026 le allocazioni nuove si salvano e si seguono nell'Allocatore («Segui senza votare»); qui restano
quelle salvate prima. Nel radar, «Monitora questa allocazione» salva sul dispositivo l'allocazione suggerita in quel momento (pool, voti,
incasso previsto). In fondo alla pagina, per ognuna: quanto avrebbe reso davvero, pool per pool, contro la
previsione, mentre le 48 ore passano e alla fine. Il conto usa `poolhist.json`: fee e incentivi pagati da ogni pool e
voti presenti, ora per ora per 8 giorni, con i voti dell'allocazione aggiunti a quelli del pool. Se nel pool ci sono
già i tuoi voti (da «I tuoi sAERO», dall'ora in cui sono arrivati), prima si tolgono: un'allocazione che hai votato
davvero non li conta due volte (prima del 28/12/2026 sì, e il reale usciva più basso, del 15% su un pool dove eri il
16%). Il risultato delle 48 ore resta salvato con l'allocazione. Niente lascia il dispositivo.

## Simulazione

A ogni giro calcola con il metodo del Radar l'allocazione migliore per una posizione di
`tracker.size` sAERO (381.000 dal 21/12/2026, prima 235.000; il segreto `SIM_SIZE`, se c'è, ha la precedenza e
quando cambia la raccolta continua con la nuova dimensione) tra i pool di tutte le chain, con al massimo 20 pool per chain come il
LeafVoter, la salva (una ogni quarto d'ora circa) e la segue per tutto il cooldown con le fee e gli incentivi che arrivano davvero, diluiti
dall'allocazione reale degli altri. Segue le opzioni caricate dal Radar: trend, concorrenza, massimo e minimo per
pool, reti, pool e ricerche scartati, picchi di volume, solo pool bluechip.

A ogni giro il monitor misura quanto hanno incassato tutte le allocazioni salvate: dollari al giorno nelle ultime 24
ore, negli ultimi 7 giorni e dall'inizio, con il confronto tra incassato e previsto. C'è anche una posizione virtuale
che si sposta solo a fine cooldown. I risultati sono in `tracker.json` sul ramo `data` e nella pagina. La raccolta non
si azzera mai da sola né da un tasto.

## Cosa impara il radar

Ogni ora `monitor/learn.py` salva i pool che il radar ha pesato per la posizione della simulazione (i 25 migliori per
la stima di adesso, i 25 migliori per le sole 48 ore e quelli delle allocazioni), con quello che sapeva di ognuno in
quel momento: voti, fee di 48 ore e delle 48 prima, la loro variazione, la media di 7 giorni, la parte delle 48 ore
nelle 6 ore migliori, quanto le ultime ore si allontanavano dalle 48 (il controllo dell'APR instabile), gli incentivi
programmati e quanto ci metteva la simulazione. Dopo il cooldown scrive accanto quanto ogni pool ha fatto davvero
(fee, incentivi) e i voti che ha avuto in media. Ne ricava due cose, nella sezione «Cosa impara il radar»:

- dove la stima ha sbagliato: delle allocazioni della simulazione degli ultimi 7 giorni, quanto della differenza tra
  stimato e incassato viene dalle fee, dagli incentivi e dai voti, e i pool che hanno sbagliato di più;
- quali impostazioni rendono di più: una volta al giorno rifà i consigli degli ultimi 14 giorni provando tutte le
  impostazioni del radar: ore di fee da cui parte la stima (48, 24, 12, 6 o l'ultima ora, portate a 48), tetto alla
  media di 7 giorni (×1; ×1,25; ×1,5; nessuno), sconto delle fee fatte in poche ore
  (nessuno, in proporzione, sopra il 15% o il 30% in 6 ore), concorrenza (nessuna, 2, 3, 5), minimo per pool (0, 5, 10,
  20, 34%), massimo per pool (100, 50, 34%), peso del trend (0, 25, 50%), APR instabile (no, oltre ×2 o ×3) e picchi di
  volume (sì, no). Tutte insieme sarebbero 86 mila combinazioni: le cerca una alla volta partendo dalle opzioni
  caricate nella simulazione, e rifà il giro finché nessuna rende di più. La migliore diventa la posizione «Radar
  imparato» della simulazione, accanto a «Radar» con le tue opzioni, e le sue due impostazioni della stima valgono anche
  per la pagina, solo se rende almeno il 5% più delle tue opzioni in tutte e due le metà del periodo e con almeno 5
  giorni di consigli chiusi: i consigli a un'ora di distanza condividono quasi tutto il cooldown, e pochi giorni sono
  pochi tentativi davvero diversi. Nella sezione c'è anche l'effetto di ogni impostazione da sola e il tasto «Usa
  queste impostazioni nel radar».

## APR ora per ora

La sezione «APR ora per ora» calcola, per ogni pool con almeno i voti scelti, l'APR di ognuna delle ultime 24 ore
complete: i ricavi di quell'ora (fee misurate e incentivi) sui voti di quell'ora, da `poolhist.json`. «Per te» lo
calcola con i tuoi voti (quelli dell'Allocatore) tutti su quel pool, diluiti dai voti che c'erano; «Per voto» per un
voto in più. Si ordina per l'ultima ora, le ultime 6 o le ultime 24; ★ segna i pool della divisione dell'Allocatore e ogni casella dice
ricavi, voti e APR di quell'ora. La simulazione e il Radar possono stimare dalle stesse ore (opzione «Calcola
sull'APR», ora anche per la simulazione), e «Cosa impara il radar» prova ogni giorno quale finestra avrebbe reso di
più.

La quota di un'ora di fee va a chi aveva votato in base ai voti letti a quel giro e a quello prima, il più grande
dei due: un relay che esce da un pool e rientra dopo pochi minuti, letto da un solo giro, lasciava il pool quasi vuoto
per tutto il giro (USDG/CRCL l'11/12/2026 alle 18: 1000 voti avevano preso lì $9,11, quanto nel resto della
settimana). Lo storico è stato riportato una volta a quanto permettono i ricavi e i voti di ogni ora (×1,5) o giorno
(×3), e USDC/HTZc ha perso i ricavi fatti del prezzo rotto di HTZc.

## Pagina e app

`https://wkisai95.github.io/solid-eureka/monitor.html`, servita da GitHub Pages dal ramo `data`
(Settings → Pages → Deploy from a branch → `data` / root). L'app Android **Monitor sAERO** carica la
pagina principale dal ramo `data`, quindi si apre sull'Allocatore e non va aggiornata quando cambia la pagina.

Ogni sezione è una finestra che si apre e si chiude toccando il titolo, e la pagina ricorda quali hai lasciato
aperte. Chiusa, una sezione tiene nel titolo la sua riga più utile (il radar la stima delle 48 ore). In alto c'è la barra delle sezioni, che resta in vista mentre scorri: il primo
tasto le chiude tutte (o le riapre tutte), gli altri aprono una sezione e ci portano. Dentro le sezioni più lunghe
si ripiegano anche le parti: nel radar le opzioni e l'elenco dei pool. Una sezione chiusa non viene disegnata finché non la apri, così la pagina si carica più in fretta; sul
telefono gli elenchi lunghi mostrano meno righe prima di «Mostra tutti».

Per ora la pagina non mostra il Radar, Cosa impara il radar, Le 10 posizioni più grandi, Simulazione (con il tasto che le carica le opzioni del
Radar), Ondate di cooldown, Posizioni grandi in uscita, Pool, Chain e Avvisi recenti: il monitor continua a
raccoglierne tutti i dati e gli avvisi continuano ad arrivare. La riga in fondo alla pagina le rimostra su quel
dispositivo; per toglierle dall'elenco basta togliere il loro nome da `HIDDEN` in `site/monitor.html`.

Dal 28/12/2026 la pagina non ha più «Altre posizioni per numero», «Voti dell'Autopilot», «Movimenti di
allocazione», «Cosa faranno gli altri allocatori», «Come ragiona», «Pool da avviare», «Tendenze fee», «Stocks
onchain», «Pool che rendono di più nel tempo» e «Incentivi in arrivo». Il monitor scrive ancora `bootstrap.json` e
`stocks.json`, che la pagina non legge più; tendenze e altri allocatori restano dati del radar.

«Raccogli i dati adesso» avvia subito un giro. La prima volta chiede un token GitHub *fine-grained* limitato a
questo repository con il solo permesso **Actions: Read and write**; il token resta salvato solo nel dispositivo.

## Giri automatici

Parte un giro ogni 5 minuti circa, da solo. Lo schedule di GitHub non basta: è «best effort», e dei giri chiesti ne fa
partire pochi, in ritardo (3 su 100 il 30/12/2026). Resta attivo solo di riserva. A tenere il ritmo è il job `next`, con la
pausa dell'ambiente `attesa`, che si crea una volta sola:

Settings → Environments → New environment → nome `attesa` → spunta **Wait timer** → `14` minuti →
Save protection rules.

Ogni giro, appena parte, ne prepara un altro che partirà dopo la pausa (senza occupare macchine durante l'attesa). La
pausa è più lunga di 5 minuti, quindi in attesa ce ne sono tre, a un terzo di pausa l'uno dall'altro: il job li conta e,
se ne manca qualcuno, lo rimette. Se si interrompe tutto, il primo giro di qualsiasi tipo (anche a mano) fa ripartire il
ritmo. Il prossimo giro si prepara prima di leggere i dati, così uno che fallisce non ferma gli altri. I giri automatici a
meno di 200 secondi da un altro non rifanno la raccolta. Un giro dura da 1 a 3 minuti, e se ne legge uno alla volta.

Per cambiare il ritmo si cambia `EVERY_MIN` nel job `next` (il numero di giri in attesa è la pausa diviso quello) e, se
scende, `MIN_INTERVAL_S`.

## Dati privati (Settings → Secrets and variables → Actions)

Il repository è pubblico, quindi i dati personali stanno solo nei secret, mai nei file:

| Secret | Contenuto |
|---|---|
| `NTFY_TOPIC` | Nome dell'argomento ntfy a cui sei iscritto. Senza, il monitor gira ma non manda notifiche. |
| `MY_POSITIONS` | Facoltativo. Numeri delle tue posizioni sAERO separati da virgola, per gli avvisi di fine cooldown. |

Gli avvisi sulle tue posizioni arrivano solo su ntfy e non compaiono nei dati pubblici.

## Avvisi

| Avviso | Quando |
|---|---|
| Posizione libera | Finisce il cooldown di una delle tue posizioni (`MY_POSITIONS`) su una chain |
| Ondata di cooldown | Nelle prossime `wave_window_h` ore si liberano almeno `wave_min_saero` sAERO di posizioni attive |
| Incentivi in arrivo | Nuovo programma da almeno `incentive_min_usd` dollari |
| Flusso di allocazione | Un pool guadagna o perde almeno `flow_min_pct`% e `flow_min_saero` sAERO in 6 ore |
| Routing | La quota di routing su $10.000 cambia di almeno `routing_change_pts` punti in 24 ore |
| Rendimento anomalo | Un pool sopra `apr_alert_min_alloc` rende almeno `apr_alert_multiple` volte la mediana |
| Parametri del protocollo | Cambia la durata del cooldown o si attivano le riduzioni del cooldown su una chain |
| Autopilot o balena riallocano | Un relay dell'Autopilot o una delle 10 posizioni più grandi sposta almeno `autopilot_move_min_saero` voti: da quali pool esce (con quanto prende in più chi resta) e dove entra |
| Cooldown dell'Autopilot | Mancano `autopilot_heads_up_min` minuti alla fine del cooldown di un relay da almeno 5 milioni di voti |
| Riepilogo | Ogni mattina dopo le `digest_hour` |

Le soglie, le chain e i loro RPC pubblici si cambiano in `config.json`.

## Esecuzione manuale

Dalla pagina con «Raccogli i dati adesso», oppure da **Actions → Monitor sAERO → Run workflow**
(*Invia una notifica di prova* controlla ntfy).

In locale:

```bash
pip install -r requirements.txt
NTFY_TOPIC=... python -m monitor.main --out out
```

## Fonti

- Contratti e indirizzi: [Dromos-Labs/metadex-public](https://github.com/Dromos-Labs/metadex-public)
- Prezzi: DexScreener. Il prezzo di un token è la mediana delle sue coppie più profonde (almeno tre: un pool
  falsato da solo non lo sposta), deve stare nella fascia del suo bene (stablecoin intorno a 1 $, ETH e BTC
  incartati o in staking intorno a ETH e BTC) e, se è molto lontano dall'ultimo, vale solo se le coppie concordano o
  se viene letto due volte. Un prezzo in memoria fuori fascia viene tolto e le ore di fee che ha gonfiato tornano al
  valore tipico del pool, insieme a quanto era stato accreditato alle posizioni. In più le fee misurate non possono
  superare 15 volte il volume scambiato dal pool per la sua fee: il resto resta in sospeso. Il sospeso è giudicato a
  ogni giro sul volume di tutto il tempo che ha atteso, non del solo ultimo giro: un vero picco di fee esce appena
  il tempo lo spiega e viene distribuito su quelle ore, mentre quello che un prezzo rotto gonfia resta fuori finché
  il prezzo non torna giusto.
- Pool: ogni sei ore il monitor rilegge la fee di ogni pool (su molti è dinamica) e, per i pool base, che non sono a
  liquidità concentrata, il tipo che dichiarano (`POOL_TYPE`: volatile o stable) e la fee dalla loro factory.
- Volumi: DexScreener, GeckoTerminal, DefiLlama
- Posizioni di liquidità (dal dispositivo): nodi pubblici delle reti, explorer Blockscout e Arcscan dove i nodi non danno
  le transazioni di un wallet, DefiLlama e candele orarie di GeckoTerminal per i prezzi passati
- Quote: KyberSwap, Velora (ParaSwap)

Non è una consulenza finanziaria.
