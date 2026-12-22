# Monitor sAERO

Monitor di Aero che gira da solo su GitHub Actions ogni 15 minuti, su tutte le chain dove gira Aero:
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

In cima alla pagina c'è il **Radar sAERO**, la vecchia app, con i dati on-chain del monitor su tutte le chain:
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

Ci sono anche «Usa questa allocazione» con il confronto tra fee attese ed effettive, il cooldown di 47 ore, la
media del mercato, i movimenti di allocazione (1, 6, 24 e 48 ore) e la tabella dei pool con ricerca e ordinamento.

### Voti dell'Autopilot

Sotto l'allocazione suggerita c'è la finestra **Voti dell'Autopilot**. L'Autopilot di Aero è fatto di contratti
*relay*: ognuno possiede una sola posizione sAERO e la alloca per tutti i suoi depositanti, con lo stesso cooldown di
47 ore delle altre. Il monitor li trova sulla chain (chiede `relayType()` e `relayConfig()` ai proprietari delle
posizioni più grandi) e per ognuno mostra i voti, il conto alla rovescia alla fine del cooldown (al secondo), i pool
in cui è con la sua quota del pool e quanto renderebbe in più chi resta se uscisse, e gli ultimi spostamenti. Nei
pool suggeriti in cui l'Autopilot ha almeno il 20% dei voti c'è una nota con la sua quota e quando può riallocare.
La finestra si chiude dal suo titolo e la pagina se lo ricorda, come il pannello delle 10 posizioni più grandi.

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

- **allocazione** di ogni posizione su ogni rete, con la quota del pool e l'APR del pool nelle ultime 48 ore;
- **cooldown** di ogni rete;
- **APR reale**: a ogni giro il monitor divide le fee e gli incentivi di ogni pool tra tutte le posizioni
  allocate, in proporzione alla loro quota. Il contratto di Aero accredita le fee ai voti allocati mentre maturano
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

## Pool da avviare

Il gioco: un gauge quasi senza voti e senza liquidità, su una coppia che altrove scambia molto. Lo voti (le fee degli
allocatori sono tutte tue) e ci metti tu un po' di liquidità in stake per far partire gli swap; le emissioni che i
tuoi voti portano al pool tornano a te, che sei quasi l'unico a fornire liquidità. Per un giorno o due l'APR a 48 ore
mostra ancora le ore morte di prima e nessun altro lo vede. `monitor/bootstrap.py` cerca due cose e le scrive in
`bootstrap.json`:

- **Da avviare**: gauge votabili con meno di 250.000 voti e meno di 100.000 $ di liquidità la cui coppia scambia
  altrove sulla rete almeno 25.000 $ al giorno, o il cui token più raro ne scambia almeno 150.000 in altre coppie.
  Lo scambio altrove viene dall'elenco DexScreener di tutti i pool di un token (fino a 30), letto a rotazione per i
  token di questi gauge: 60 a giro, ognuno riletto ogni sei ore, saltando il giro che legge lo snapshot orario del
  mercato. Dove un token non è ancora stato letto vale lo snapshot orario. Gli altri pool Aero della stessa coppia
  sono contati a parte. Un pool che DexScreener non elenca conta come vuoto solo se non ha fee misurate da due
  giorni e il suo cap è al minimo.
- **Appena partiti**: gauge con meno di 3 milioni di voti le cui fee misurate nelle ultime 24 ore sono almeno 10 $
  e almeno quattro volte quelle delle 24 ore prima. Con la quota del primo votante (chi l'ha avviato), come si sono
  mossi voti e liquidità, l'APR a ritmo di oggi contro quello a 48 ore, e un avviso quando nelle ultime 6 ore non è
  entrato quasi niente.
- **Emissioni**: ogni evento di allocazione porta le emissioni per voto al secondo (oggi circa 0,0011 AERO per voto
  al giorno) e ogni gauge ha un cap in AERO al secondo (`FactoryRegistry.emissionCap`), riletto a ogni giro. A
  un gauge va il minore tra voti × emissioni per voto e il cap. Un operatore riscrive ogni
  pochi minuti i cap dei gauge che incassano, e questi seguono le fee: a ogni giro il monitor misura quanto vale il
  cap rispetto al ritmo delle fee delle ultime 3 ore (di solito circa 2 volte) e lo esporta. Un gauge fermo resta
  al cap che aveva, di solito il minimo (8,64 AERO al giorno).

La sezione «Pool da avviare» della pagina porta tutto in dollari al giorno per i voti che ci metteresti e per la
liquidità che metteresti. Sono due campi suoi, salvati sul dispositivo: i voti non toccano l'Allocation Power del
radar e, finché il campo è vuoto, valgono quelli del radar.

- **Fee**: quello che il pool scambia già, più il volume della coppia altrove × la quota che la tua liquidità
  avrebbe sulla coppia, il tutto × la fee del pool; a te la parte dei tuoi voti. Dove la coppia non scambia altrove
  vale la metà di quello che darebbero, alla stessa quota di liquidità, le altre coppie del token più raro. Se il
  pool ha già almeno 2.000 $ di liquidità, la tua non conta più di quanto rende oggi ogni dollaro già dentro
  (volume su liquidità): vale la stima più bassa.
- **Emissioni**: il minore tra quello che chiamano i voti e il cap ricalcolato sulle fee stimate, per la tua parte
  della liquidità del pool. Se il cap di oggi è più alto di così la riga lo segnala («cap ancora alto»).
- **Confronto**: l'allocazione del radar ricalcolata per gli stessi voti, che non chiede capitale.

Sono stime grezze: assumono che la tua liquidità prenda volume quanto la sua quota sulla coppia, a parità di fee e
di range, che quella già nel pool continui a scambiare come oggi, e che tutta sia in stake. Per misura, a ogni giro il monitor calcola come va davvero ai pool Aero piccoli che
già scambiano (la loro quota di volume divisa per la loro quota di liquidità: mediana e quartili) e la pagina lo
scrive sotto l'elenco. Serve capitale tuo, con il rischio di impermanent loss; il gas non è contato. Dal contratto
del gauge: le emissioni maturano solo sulla liquidità in stake e dentro il range (quelle maturate mentre nessuna
posizione è nel range vanno perse), e chi incassa o ritira entro un numero minimo di blocchi dal deposito perde le
emissioni di quella posizione (su Base, a novembre 2026, 75 blocchi: circa 15 secondi, una regola contro la
liquidità just-in-time).

## Tendenze fee

Per ogni pool con almeno 50.000 voti (i 160 più votati) il monitor legge da GeckoTerminal le candele orarie delle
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
  ore è un segnale del modello delle fee; la sezione Tendenze li elenca e li accosta ai giorni di mercato anomali.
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
«Prevedi il comportamento degli altri allocatori» del radar e la finestra «Cosa faranno gli altri allocatori» li
prevedono (`monitor/others.py`):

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
- **Finestra**: voti liberi e in uscita dal cooldown, voti attesi in movimento ora per ora, pool dove ne arriveranno
  e da dove ne usciranno di più, le posizioni che ne sposteranno di più (con abitudine e pool) e le probabilità
  di ogni gruppo. Dati in `others.json`.
- **Simulazione**: caricata dal radar, l'opzione vale anche per lei.

## Allocazioni monitorate

Nel radar, «Monitora questa allocazione» salva sul dispositivo l'allocazione suggerita in quel momento (pool, voti,
incasso previsto). In fondo alla pagina, per ognuna: quanto avrebbe reso davvero, pool per pool, contro la
previsione, mentre le 48 ore passano e alla fine. Il conto usa `poolhist.json`: fee e incentivi pagati da ogni pool e
voti presenti, ora per ora per 8 giorni, con i tuoi voti aggiunti a quelli del pool. Il risultato delle 48 ore resta
salvato con l'allocazione. Niente lascia il dispositivo.

Con cinque o sei campioni per giorno della settimana sono tendenze, non certezze: accanto a ogni giorno c'è il
numero di settimane viste.

## Stocks onchain

Le azioni tokenizzate su Robinhood Chain (NVDA, TSLA, SPY…: i token dei pool Aero il cui simbolo è un ticker USA,
tranne U che lì è una stablecoin) e
su Base (NVDAc, TSLAc…: i token azionari con la «c» finale, 8 decimali e indirizzo che inizia con `0xb2` e venti zeri;
più i fondi WisdomTree `wt…`). Una volta per ogni ora (al primo giro dell'ora, ad almeno 40 minuti dalla lettura
prima) il monitor legge per ognuno, da DexScreener, tutti i suoi pool sui DEX
della rete: volume e operazioni dell'ultima ora (acquisti e vendite), prezzo, variazione del prezzo, liquidità e
volume delle 24 ore; dalla chain legge la supply (`totalSupply`), che da un'ora all'altra dice quante azioni sono state
portate sulla chain o tolte. Tiene 7 giorni di storia oraria in `state.json.gz` e scrive `stocks.json` sul ramo
`data` (72 ore per rete, 48 per titolo).

Nella pagina, sotto il Radar, scegli il periodo (1, 2, 6 o 12 ore): per ogni rete il volume del periodo con la
variazione sulle ore subito prima e sulle stesse ore di ieri, le operazioni, la supply portata sulla chain o tolta e il
grafico delle ultime 72 ore con il periodo in evidenza e la fascia della borsa di New York aperta; poi la tabella dei
titoli della rete scelta per lo stesso periodo (prezzo e sua variazione, volume e sua variazione, operazioni, con la
quota di acquisti per l'ultima ora, supply, volume 24 ore, barre delle ultime 24 ore), con ricerca. Le ore senza
lettura contano alla media delle altre del periodo. In `config.json` `"stocks": {"add": [...], "skip": [...]}` aggiunge o toglie token (chiavi `chain:indirizzo`).

## Simulazione

Ogni giro (circa ogni 15 minuti) calcola con il metodo del Radar l'allocazione migliore per una posizione di
`tracker.size` sAERO (381.000 dal 21/12/2026, prima 235.000; il segreto `SIM_SIZE`, se c'è, ha la precedenza e
quando cambia la raccolta continua con la nuova dimensione) tra i pool di tutte le chain, con al massimo 20 pool per chain come il
LeafVoter, la salva e la segue per tutto il cooldown con le fee e gli incentivi che arrivano davvero, diluiti
dall'allocazione reale degli altri. Segue le opzioni caricate dal Radar: trend, concorrenza, massimo e minimo per
pool, reti, pool e ricerche scartati, picchi di volume.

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
calcola con i sAERO del Radar tutti su quel pool, diluiti dai voti che c'erano; «Per voto» per un voto in più. Si
ordina per l'ultima ora, le ultime 6 o le ultime 24; ★ segna i pool dell'allocazione del Radar e ogni casella dice
ricavi, voti e APR di quell'ora. La simulazione e il Radar possono stimare dalle stesse ore (opzione «Calcola
sull'APR», ora anche per la simulazione), e «Cosa impara il radar» prova ogni giorno quale finestra avrebbe reso di
più.

«Pool che rendono di più nel tempo» mostra, per i pool migliori sia per 1000 sAERO sia per la dimensione della
simulazione, quanto avrebbero reso i sAERO del Radar tutti lì («Per te», ora per ora con i voti che il pool aveva,
da `poolhist.json`), lo stesso senza le 6 ore migliori, la stima del Radar con i voti di adesso (★ se è nella sua
allocazione) e quanto avrebbero reso 1000 sAERO. ⚡ segna i pool in cui quelle 6 ore sono quasi tutto il reso e quelli
in cui i voti sono cresciuti o calati di molto: sono i pool che a posteriori sembrano i migliori e che il Radar non
sceglie, perché un picco di rado si ripete e dopo arrivano molti voti (WETH/TLOS il 16/12/2026: il 72% del reso di 7
giorni in 6 ore, poi voti ×6).

La quota di un'ora di fee va a chi aveva votato in base ai voti letti a quel giro e a quello prima, il più grande
dei due: un relay che esce da un pool e rientra dopo pochi minuti, letto da un solo giro, lasciava il pool quasi vuoto
per tutto il giro (USDG/CRCL l'11/12/2026 alle 18: 1000 voti avevano preso lì $9,11, quanto nel resto della
settimana). Lo storico è stato riportato una volta a quanto permettono i ricavi e i voti di ogni ora (×1,5) o giorno
(×3), e USDC/HTZc ha perso i ricavi fatti del prezzo rotto di HTZc.

## Pagina e app

`https://wkisai95.github.io/solid-eureka/`, servita da GitHub Pages dal ramo `data`
(Settings → Pages → Deploy from a branch → `data` / root). L'app Android **Monitor sAERO** carica la stessa pagina
dal ramo `data`, quindi non va aggiornata quando cambia la pagina.

Nella sezione «Le tue posizioni» scrivi i numeri delle tue sAERO: restano salvati solo nel dispositivo.

Ogni sezione è una finestra che si apre e si chiude toccando il titolo, e la pagina ricorda quali hai lasciato
aperte. Chiusa, una sezione tiene nel titolo la sua riga più utile (il radar la stima delle 48 ore, «Pool da
avviare» quanti ne ha trovati). In alto c'è la barra delle sezioni, che resta in vista mentre scorri: il primo
tasto le chiude tutte (o le riapre tutte), gli altri aprono una sezione e ci portano. Dentro le sezioni più lunghe
si ripiegano anche le parti: nel radar le opzioni, in «Tendenze fee» le card del mercato, in «Pool da avviare» le
spiegazioni. Una sezione chiusa non viene disegnata finché non la apri, così la pagina si carica più in fretta; sul
telefono gli elenchi lunghi mostrano meno righe prima di «Mostra tutti».

Per ora la pagina non mostra Le 10 posizioni più grandi, Simulazione (con il tasto che le carica le opzioni del
Radar), Ondate di cooldown, Posizioni grandi in uscita, Pool, Chain e Avvisi recenti: il monitor continua a
raccoglierne tutti i dati e gli avvisi continuano ad arrivare. La riga in fondo alla pagina le rimostra su quel
dispositivo; per toglierle dall'elenco basta togliere il loro nome da `HIDDEN` in `site/index.html`.

«Raccogli i dati adesso» avvia subito un giro. La prima volta chiede un token GitHub *fine-grained* limitato a
questo repository con il solo permesso **Actions: Read and write**; il token resta salvato solo nel dispositivo.

## Giri automatici

Il workflow parte ogni 15 minuti con lo schedule di GitHub (ai minuti 7, 22, 37 e 52). Lo schedule di GitHub è
«best effort» e sui repository nuovi a volte non parte per ore. Per avere comunque un giro ogni 15 minuti circa,
crea una volta l'ambiente di riserva:

Settings → Environments → New environment → nome `attesa` → spunta **Wait timer** → `14` minuti →
Save protection rules.

Da quel momento ogni giro ne prepara un altro che parte dopo la pausa dell'ambiente (senza occupare macchine durante
l'attesa), e un avvio manuale fa ripartire il ciclo se si è interrotto. Lo schedule di GitHub resta attivo: i giri
automatici troppo vicini a un altro (meno di 8 minuti) non rifanno la raccolta.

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
- Quote: KyberSwap, Velora (ParaSwap)

Non è una consulenza finanziaria.
