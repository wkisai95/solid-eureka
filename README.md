# Allocatore sAERO

Dice quanto rendono davvero i tuoi sAERO, ora per ora, e come dividere i voti tra le pool di Aero per incassare di più
nelle prossime 47 ore, cioè per tutto il tempo in cui un'allocazione resta bloccata. Tiene il conto di quanto ci prende,
e segue le tue pool LP.

- Pagina: <https://wkisai95.github.io/solid-eureka/> (la stessa che apre l'app Android)
- Dati nuovi ogni 5 minuti circa, da tutte le reti di Aero: Base, OP, Ethereum, Arbitrum, Ink, Robinhood, Arc, Elysium
- Li raccoglie il monitor, che ha una pagina sua con le posizioni di liquidità e tutto il resto:
  [docs/MONITOR.md](docs/MONITOR.md)

Riscritto da zero il 30 dicembre 2026. Del Radar di prima restano le richieste, non il calcolo.

## Che cosa sbagliava il Radar

Le misure erano giuste: le fee contate dal monitor tornano con quelle di
[DefiLlama](https://defillama.com/protocol/aero) entro il 6% (24 ore, 7 giorni e 30 giorni). Sbagliava la stima.
Prendeva l'ultima resa di ogni pool come se dovesse durare, e tra centinaia di pool sceglieva quelle con la resa più
alta: spesso pool nel mezzo di un picco, che nelle 47 ore dopo finisce e intanto attira altri voti. Per rimediare si
erano aggiunte una ventina di opzioni, una sopra l'altra.

## Il calcolo

Il codice è in `engine/`, ed è tutto qui.

1. **Le fee, ripulite dal calendario** (`season.py`). Le pool di azioni tokenizzate, quando Wall Street è chiusa, fanno
   circa il 60% di un giorno normale, le altre l'85%. Il ritmo di ore, fine settimana e festivi si misura sullo storico
   e si toglie prima di confrontare le pool.
2. **Due memorie per pool** (`model.py`). Quanto ha reso ogni voto rispetto al voto medio di Aero: una media corta
   (metà del peso nelle ultime 12 ore) e una lunga (4 giorni).
3. **Quanto ne resta.** Una regressione di Poisson, rifatta a ogni giro su tutte le pool e su tutto lo storico, impara
   quanto di quella resa rimane nelle 47 ore dopo. Chi rende meno della media risale un po'; sopra una volta e mezza la
   media quasi tutto l'eccesso sparisce. Una seconda stima dice quanto i voti in arrivo diluiranno quelli di adesso. Gli
   incentivi sono quelli già in programma. Da una pool con meno di 10.000 voti non ci si aspetta mai più del doppio di
   quanto ha pagato nelle ultime 48 ore: la memoria lunga tiene per giorni un colpo già finito, e per uno stake piccolo una
   pool ferma e senza voti sembrava la migliore di tutte.
4. **Il controllo di ogni ora.** A ogni giro, cioè a ogni raccolta di dati, confronta una per una le ultime 12 ore di ogni
   pool, contate all'indietro da quel minuto, con quello che la memoria corta si aspettava allora, tolto il movimento comune
   a tutte. Conta in quante la pool ha fatto meglio: se rende
   più della media ma ha superato l'atteso in meno di metà delle ore, è stato un colpo solo e la previsione scende.
   L'ultima ora conta anche da sola: dice se un picco è ancora acceso. Quanto pesano lo impara la regressione.
5. **La divisione** (`allocate.py`). La migliore entro i limiti: l'ultimo voto rende uguale in ogni pool. Con `p` gli
   incassi attesi di una pool, `o` i voti degli altri e `x` i tuoi, incassi `p·x/(o+x)`: per un gruppo di pool la
   soluzione è una formula, e la ricerca prova quali pool mettere nel gruppo. Percentuali intere; una rete in più entra
   solo se aggiunge almeno 2 $. Di partenza al massimo 10 pool e il 20% dei voti in ognuna, una sola per token e tre di
   azioni: serve a non finire molto sotto il voto medio ([qui](#non-finire-molto-sotto-il-voto-medio) quanto).
6. **La verifica** (`track.py`). A ogni giro il motore scrive l'allocazione che farebbe in quel momento con 1, 2, 3, 5, 8,
   10, 15 e 20 pool e quanto si aspetta. Da lì in poi, per 47 ore, ogni giro la confronta con quello che quei voti hanno
   incassato davvero fino a quel minuto e con il voto medio: in ogni momento ce ne sono quasi 600 in verifica. La pagina
   mostra il confronto, e il rapporto degli ultimi 30 giorni, a 47 ore finite (le chiude il primo giro dopo), corregge le
   stime nuove. Nelle medie ogni allocazione pesa il tempo fino alla successiva, al massimo tre ore: tante sono quelle tra
   una prova e l'altra rifatte sul passato. Quando il modello cambia (`VERSION` in `model.py`) le prove passate si rifanno
   da sole, in una decina di minuti; le stime fatte dal vivo restano come erano. Con le stesse prove misura quanto arriva
   di quello che si promette a stake di grandezze diverse, e la pagina corregge la stima: più lo stake è piccolo, più va in
   pool dove votano in pochi e che pagano a strappi, e meno ne arriva.
7. **Impara dalle prove** (`learn.py`). Ogni 3 ore finisce una prova nuova, e 1.000 varianti dell'algoritmo, ognuna con 19
   leve spostate a caso (il peso della memoria corta, il freno ai picchi, le azioni, i voti in arrivo…), rifanno tutte
   quelle già finite: la divisione con 3, 8 e 20 pool, poi le sue 47 ore come sono andate davvero. Chi avrebbe incassato di
   più conta di più, e le leve vanno alla media pesata: con poche prove restano vicine a zero, cioè ai calcoli dei punti
   sopra, e se ne allontanano a mano a mano che le prove si accumulano. Ogni due giorni di storico c'è un esame: le leve
   come le avrebbero messe le prove finite fino ad allora, usate sui due giorni dopo. Se imparare così non avesse fatto
   incassare di più, le leve tornano a zero da sole. Quello che impara cambia la scelta delle pool e la divisione, non la
   cifra stimata: con le leve la stima prometterebbe il 12% di troppo, con i calcoli dei punti sopra l'1%.
8. **Uno stake alla volta** (`when.py`). Gli stake di un wallet non si spostano insieme: ognuno ha le sue pool e il suo
   orario, e quando sceglie conta anche i voti che gli altri hanno già messo, perché nella stessa pool si toglierebbero
   incassi a vicenda. Quanto rende così si misura ogni 3 ore sulle prove; se smettesse di convenire, la pagina tornerebbe da
   sola a una divisione unica.

## Quanto ci prende

Prove rifatte sullo storico, 47 ore alla volta, dal 3 al 30 dicembre 2026, con 381.000 voti. Ogni previsione usa solo i
dati che c'erano in quel momento, un modello imparato solo sui giorni prima e quello che avevano insegnato le prove finite
fino ad allora.

| | Stimato | Incassato | Meno del voto medio | Stima entro il 25% |
|---|---|---|---|---|
| 1 pool | 250 $ | 237 $ | 23% delle volte | 53% |
| 3 pool | 253 $ | 242 $ | 11% | 59% |
| 10 pool (come parte la pagina) | 270 $ | **260 $** | 1% | 67% |
| 20 pool | 275 $ | 264 $ | meno dell'1% | 67% |
| Radar di prima | 328 $ | **216 $** | 29% | 48% |
| Voto medio di Aero | | 164 $ | | |

Le impostazioni del modello (le due memorie, il punto oltre cui l'eccesso sparisce, il controllo delle ore) sono state scelte
guardando gli stessi giorni, quindi dal vivo ci si può aspettare qualcosa di meno. I risultati veri si aggiungono da soli
nella pagina, in «Quanto ci prende». Circa metà dell'errore che resta viene dal mercato intero: nessuno sa quante fee farà
Aero nei prossimi due giorni.

### Non finire molto sotto il voto medio

Fino al primo gennaio 2027 la pagina partiva da 8 pool con al massimo il 40% dei voti in ognuna. Con poche pool basta che se
ne spenga una. E molte pool non bastano, se si muovono insieme: la sera del 31 dicembre cinque pool con AERO o fBOMB rendevano
da 2,7 a 7 volte la media, la divisione ne prendeva quattro, e nelle ore dopo sono scese tutte. Per questo ora non ne
mette due con lo stesso token (ETH, BTC, dollari ed euro non contano: prezzano tutte le altre) e non più di tre di azioni.

350.000 voti divisi a ogni ora dal 24 novembre al 30 dicembre 2026, con previsioni fatte solo sui giorni prima:

| | Volte il voto medio | Meno del voto medio | Meno del 90% | Una volta su 20 peggio di | La peggiore |
|---|---|---|---|---|---|
| 1 pool | 1,38 | 25% | 16% | 0,73 | 0,06 |
| 3 pool, al massimo il 40% in ognuna | 1,43 | 12% | 5% | 0,90 | 0,58 |
| 8 pool, al massimo il 40% (come partiva la pagina) | 1,51 | 6% | 1% | 0,99 | 0,60 |
| 10 pool, al massimo il 20% | 1,51 | 3% | 0,1% | 1,04 | 0,83 |
| **10 pool, 20%, una per token e tre di azioni (come parte ora)** | 1,51 | 2% | 0,2% | 1,04 | 0,80 |
| 15 pool, 20%, una per token e tre di azioni | 1,54 | 1,5% | 0,2% | 1,08 | 0,84 |

Una per token cambia poco in un mese normale, e serve proprio nelle sere come quella: rifatta alle 19 del 31 dicembre, nelle
26 ore dopo la divisione di prima ha reso 0,8 volte il voto medio, quella di adesso 1,0. Accanto a ogni numero di pool la
pagina scrive quante volte su 100, negli ultimi 30 giorni, sarebbe finito sotto il voto medio.

Provati e lasciati fuori, perché tolgono incasso più di quanto proteggano o cambiano poco: meno peso alle pool che in passato hanno
deluso, a quelle che pagano a strappi, a quelle che stanno correndo adesso, una divisione che conta anche quanto è incerta
ogni pool, un minimo per pool più alto (con il 3% ne restano sei, e il rischio torna al 6%).

#### Quale limite rende di più

L'algoritmo di adesso, apprendimento compreso, rifatto ogni tre ore dal 24 novembre al 31 dicembre 2026 con 350.000 voti.
Una pool che ha reso più di quattro volte il voto medio conta come se ne avesse rese quattro: un colpo di fortuna non dice
niente sui limiti. In più o in meno rispetto a 10 pool al 20%:

| | Incasso | Dove cade 9 volte su 10 | Meno del voto medio |
|---|---|---|---|
| 10 pool, 10% | −1,9% | da −3,8 a +0,3 | 1% |
| 10 pool, 15% | −0,6% | da −1,4 a +0,1 | 0,3% |
| **10 pool, 20% (come parte la pagina)** | | | 3% |
| 10 pool, 25% | +0,3% | da −0,4 a +1,0 | 4% |
| 10 pool, 40% | +0,4% | da −1,1 a +1,9 | 6% |
| 10 pool, nessun limite | +0,7% | da −1,5 a +3,0 | 7% |
| 5 pool, 20% | −3,3% | da −4,4 a −2,2 | 7% |
| 15 pool, 20% | +1,2% | da +0,8 a +1,5 | 2% |
| 20 pool, 20% | +1,4% | da +0,9 a +1,9 | 1% |

Tra il 15% e nessun limite l'incasso è lo stesso, a meno del caso; a cambiare è il rischio. Il numero di pool conta di più, ma
oltre 15 quasi niente. Ogni mese si rifà con `tests/limits.py`, perché lo storico è ancora corto.

### Il controllo di ogni ora

Le medie di 12 ore e di 4 giorni non vedono se una pool paga bene ora dopo ora o se ha avuto un'ora fortunata, né se un
picco si è appena spento. Le ultime 12 ore, guardate una per una, sì. Sulle pool che rendono tra 1,5 e 3,5 volte la media,
quanto hanno reso nelle 47 ore dopo rispetto al previsto (dal 24 novembre al 28 dicembre 2026, ogni ora):

| Ore su 12 meglio dell'atteso | Senza il controllo | Con il controllo |
|---|---|---|
| 0 o 1 | 0,67 | 0,86 |
| 2 o 3 | 0,85 | 0,99 |
| 4 o 5 | 0,91 | 0,97 |
| 6 o 7 | 1,00 | 0,98 |
| 8 o più | 1,01 | 0,98 |

| Ultima ora, rispetto all'atteso | Senza il controllo | Con il controllo |
|---|---|---|
| meno di 0,3 volte | 0,81 | 1,00 |
| tra 0,3 e 0,8 | 0,85 | 0,94 |
| tra 0,8 e 1,8 | 0,96 | 0,97 |
| tra 1,8 e 3,3 | 1,06 | 1,01 |
| oltre 3,3 volte | 1,15 | 1,03 |

Nelle stesse ore, con i dati come si vedevano allora (le foto pubblicate dal monitor) e modelli imparati solo sui giorni
prima, 381.000 voti hanno preso, in volte il voto medio:

| | Senza | Solo l'ultima ora | Le ultime 12 | Differenza, e dove cade 9 volte su 10 | Meno del voto medio |
|---|---|---|---|---|---|
| 1 pool | 1,27 | 1,31 | 1,35 | +6% (da 0 a +13) | 24% delle volte, come prima |
| 3 pool | 1,36 | 1,39 | 1,41 | +4% (da +1 a +9) | dal 20 al 12% |
| 8 pool | 1,41 | 1,47 | 1,49 | +6% (da +1 a +11) | dall'11 al 6% |
| 20 pool | 1,46 | 1,52 | 1,54 | +5% (da +2 a +9) | 2% |

Il guadagno è stato più grande nella prima metà del periodo (8% con 8 pool) che nella seconda (2%). La precisione della
cifra stimata è rimasta quella di prima. Provati e lasciati fuori, perché non aiutano: un peso diverso per ognuna delle 12
ore (impara il rumore), il movimento dell'ultima ora di tutto il mercato, i voti entrati nell'ultima ora, gli scarti a
blocchi di 12 o 47 ore. Si rifà con `tests/check.py`.

### Quanto aggiunge imparare dalle prove

Nelle stesse ore, sempre con i dati come si vedevano allora e imparando ogni giorno solo dalle prove già finite, 381.000
voti hanno preso, in volte il voto medio:

| | Senza imparare | Imparando | Differenza, e dove cade 9 volte su 10 |
|---|---|---|---|
| 1 pool | 1,38 | 1,42 | +2,5% (da −2 a +8) |
| 3 pool | 1,40 | 1,41 | 0% (da −1 a +2) |
| 5 pool | 1,42 | 1,48 | +5% (da +1 a +9) |
| 10 pool | 1,50 | 1,51 | +0,5% (da 0 a +1) |
| 20 pool | 1,54 | 1,53 | 0% (da −1 a +1) |

È poco, e con molte pool quasi niente. Non è il modo di imparare: è che quasi tutto l'errore che resta non si può prevedere.
Il primo gennaio 2027 sono stati provati, sempre in avanti e sugli stessi giorni:

- più di 100 segnali in più: memorie da un'ora e mezza a due settimane, stesse ore dei giorni prima, altre pool dello
  stesso token o della stessa coppia, volume della coppia ovunque, liquidità, prezzi e ampiezza, fine settimana pool per
  pool, età, incentivi passati, voti che entrano ed escono, e chi li sposta: anche seguire gli stakes che hanno votato
  meglio. Sulle pool che si possono scegliere nessuno sposta la previsione di più del 3%, e tutti insieme la peggiorano;
- altri modi di imparare: alberi di decisione sopra la regressione, somme al posto dei prodotti, un calcolo per ogni tratto
  delle 47 ore, medie di più modelli, una seconda regressione sulle sole pool che si scelgono, la pendenza esatta
  dell'incasso al posto delle varianti a caso, 2.400 varianti invece di 1.000, le stesse prove in mercati con metà delle
  pool tolte a caso, giorni vecchi che contano meno;
- aspettare, dopo lo sblocco, il momento in cui la divisione promette più del solito.

Nessuno fa meglio di quello che c'è, o lo fa di meno di quanto cambia per caso. Si rifà con `tests/learn.py`.

### Uno stake alla volta

Le pool che rendono di più prendono pochi voti e non restano in cima a lungo. Voti che si spostano un pezzo alla volta, e non
tutti nelle stesse pool, ne trovano di più. Nelle stesse ore, con previsioni fatte solo sui giorni prima, 381.000 voti divisi
in più stake hanno incassato in più, rispetto a spostarli tutti insieme nelle stesse pool:

| Stake | Pool per stake | Stessa ora | Dopo 6 ore | Dopo 12 ore | Le due metà del periodo, a 12 ore |
|---|---|---|---|---|---|
| Due uguali | 3 | +1,8% | +5,3% | **+6,5%** | +7,0% e +5,8% |
| | 8 | +2,4% | +4,9% | **+7,5%** | +8,5% e +5,0% |
| Uno grande, uno da un decimo | 3 | +1,7% | +2,9% | **+3,2%** | +3,1% e +3,2% |
| | 8 | +2,6% | +3,2% | **+4,3%** | +4,5% e +3,5% |
| Tre uguali | 3 | +3,5% | +9,4% | **+10,1%** | +10,7% e +7,1% |
| | 8 | +4,0% | +10,1% | **+10,6%** | +11,0% e +9,1% |

Più di 12 ore non aggiungono altro. In mercati con metà delle pool tolte a caso il vantaggio è un po' più piccolo, ma c'è
quasi sempre (almeno 11 volte su 12). Il motore lo rimisura ogni 3 ore con il modello di adesso e viene un po' più basso: 4%,
3% e 8%. Due stake che si liberano a meno di 6 ore l'uno dall'altro si muoverebbero sempre insieme: la pagina fa aspettare 12
ore il più piccolo, una volta sola, e da lì in poi restano sfalsati. Oggi Aero non lascia dividere uno stake in due: la
funzione c'è nel contratto (`withdrawToNFT`) ma è riservata.

### Quando riallocare

Una divisione rende soprattutto all'inizio. Rifatta a ogni ora dal 14 novembre al 30 dicembre 2026 con 8 pool, ha preso 2,3
volte il voto medio nelle prime 6 ore, 1,4 nella seconda metà del primo giorno, 1,2 nel secondo e 1,1 dopo lo sblocco. Quindi
conviene rifarla appena i voti si liberano: aspettare un'ora toglie in media lo 0,4% degli incassi, 6 ore il 2,5%, 12 ore il
5%, un giorno l'8%. Spostare solo sopra una certa soglia di guadagno atteso non cambia il risultato, tolti i picchi fortunati.

L'orario non conta in modo riconoscibile. Le divisioni fatte verso le 17 hanno reso il 3% in più della media e quelle fatte
verso le 7 il 3,5% in meno, ma differenze così escono per caso una volta su quattro, e le due metà dello storico indicano
orari diversi. Il motore rifà il conto ogni 3 ore (`when.py`) e la pagina lo mostra in «Verifica»: se un orario si
stacca davvero, lo scrive.

## La pagina

Quattro sezioni, dalla barra in basso. La grafica è una pista d'atterraggio vista dall'alto: vernice bianca sull'asfalto
per quello che è successo, giallo per quello che è tuo, blu per tutti gli altri.

- **sAERO**. A schermo, per ogni stake e per le ultime 24 ore, 48 ore e 7 giorni: l'APR effettivo, i dollari al giorno,
  quante volte il voto medio e il posto in classifica tra gli stakes con almeno 100 mila sAERO. Con più stakes, in cima,
  quanto fanno al giorno tutti insieme. Toccando uno stake escono la classifica anche tra quelli sopra i 10 mila e i
  dettagli ora per ora: una luce per ognuna delle 168 ore, le ore di ogni giorno con incassi, APR e voto medio di Aero,
  ogni ora pool per pool (quanto ha pagato la pool, a quanti voti, la tua parte), quanto ha reso ogni scelta degli ultimi
  7 giorni. Sotto, le **prossime 47 ore**: con più stakes quale tocca spostare e quando, poi quanto fai restando e quanto
  spostando, in tutto, al giorno e rispetto al voto medio, le opzioni, la divisione dei voti, quante pool usare. Consiglia di spostare solo se il guadagno atteso è almeno del
  15%, perché spostando resti bloccato altre 47 ore. «Segui senza votare» salva la divisione di adesso e dopo 47 ore
  dice quanto avrebbe reso.

  Ogni pool della divisione dice l'APR che i tuoi voti avrebbero preso lì nelle ultime 24 ore, 48 ore e 7 giorni, e quanto
  ti ha reso l'ultima volta che ci sei stato. Toccandola escono 1, 6 e 12 ore, la stima, il grafico ora per ora con il
  voto medio di Aero (le ultime 12 ore, ognuna contro quello che ci si aspettava, 48 ore o 7 giorni), in quante ore ha
  superato l'atteso e quanto questo sposta la previsione, i numeri di ogni ora e tutte le volte che l'hai votata negli
  ultimi 35 giorni. Con la ✕ una pool esce e la divisione si ricalcola senza di lei; le scartate si rimettono da sotto
  l'elenco.
- **LP**. Le tue posizioni di liquidità, concentrate e basic, su tutte le reti: profitto con e senza rewards, impermanent
  loss, prezzi dei token, dove sta il prezzo nel range. Le legge dal telefono, dai nodi pubblici: prima che cosa c'è
  adesso, poi le transazioni del wallet, da cui vengono depositi, ritiri e rewards, anche delle pool già chiuse. Quello che
  trova resta in memoria sul dispositivo: riaprendo si rivede subito, senza chiedere niente ai nodi, con scritto di quando
  è. Si rilegge solo con «Aggiorna», e finché la lettura nuova non è finita resta sullo schermo quella di prima. I conti
  sono gli stessi della pagina Monitor, spiegati in [docs/MONITOR.md](docs/MONITOR.md).

  La spunta accanto a ogni pool dice se conta nel profitto in cima. All'inizio contano quelle dove c'è qualcosa adesso, e
  quelle chiuse stanno in un pannello, «Pool chiuse», senza spunta. Le scelte restano sul dispositivo.

  «Leggi da DeBank» prende le pool dal testo della tua pagina di DeBank: lo copi tu e lo incolli, perché i termini di DeBank
  non permettono a un programma di leggere le sue pagine. Le pool di Aero scritte lì vengono cercate su tutte le reti; di
  quelle su altre app restano il nome, l'app e il valore del momento in cui hai copiato.
- **Pool**. Ricerca per token, rete o tipo («bluechip», «azioni» e «protocollo» trovano quei gruppi), ordine a scelta, e
  un tasto per escludere in blocco quello che la ricerca trova. Nel dettaglio ci sono anche i voti del protocollo e gli
  AERO alle LP per ogni $ di fee: si vedono, ma non entrano nel calcolo.
- **Verifica**. Quanto ci prende il calcolo: ora per ora dalla previsione alla fine, giorno per giorno dopo 12 ore e dopo
  47, le previsioni vere ancora in corso, che cosa ha imparato dalle prove, quando conviene riallocare, e come funziona.
  Di ogni verifica dice anche i dollari al giorno, quante volte il voto medio e il posto che la divisione avrebbe avuto
  tra gli stakes con almeno 100 mila voti nelle stesse ore. La parte di stima attesa a ogni ora segue l'orologio delle
  pool e come sono arrivati i soldi nelle previsioni finite prima: nelle prime ore di più, perché i picchi sono ancora
  accesi.

Da 600 pixel in su, come sullo schermo interno di un telefono pieghevole, quello che sta uno sotto l'altro va in due
colonne: gli stakes, la scelta accanto alla divisione, l'elenco delle pool, la tabella delle verifiche accanto al suo
grafico. Aprendo o chiudendo il telefono la pagina si ridispone da sola e i grafici si ridisegnano. È provata a 369×905 e
707×823, lo schermo esterno e quello interno di uno Z Fold6, a 823×707 e con lo zoom dello schermo più alto.

In **Opzioni** ci sono quelle principali del Radar. «Calcola sull'APR» mette al posto della previsione nuova la stima che
faceva lui: le fee delle ultime 48, 24, 12, 6 ore o dell'ultima, più gli incentivi programmati, con il tetto della media di
7 giorni, lo sconto delle fee fatte in poche ore, la concorrenza attesa, il peso del trend e il taglio dei picchi. I dati
arrivano dal monitor, gli stessi che leggeva il Radar (`engine/radar.py`): con le stesse opzioni la divisione è la stessa,
salvo qualche punto dove il calcolo nuovo riempie meglio. «Scarta le pool con APR instabile», il minimo, il massimo, «Una
sola pool per token», le reti e «Solo pool bluechip» valgono con tutte e due le stime. Dal 24 novembre al 28 dicembre 2026, ogni tre ore e con al massimo
8 pool, tolti i tre giorni in cui una pool sola ha reso dieci volte le altre, le finestre hanno preso tra 1,31 e 1,37 volte
il voto medio e la previsione nuova, con il controllo di ogni ora, 1,46. Negli ultimi dieci giorni però erano alla pari.

Al primo avvio riprende dal Radar i voti, le esclusioni, le reti spente e «solo bluechip»; non riprende il minimo per
pool, che con valori alti (34%) costringeva a poche pool. Gli indirizzi restano sul dispositivo.

### Come misura l'APR effettivo

Per ogni ora degli ultimi 8 giorni: quello che ogni pool ha pagato ai suoi voti (fee misurate sul gauge e incentivi,
`poolhist.json`) per la parte di quei voti che era della posizione, dovunque fosse allora (`l` in `pos/N.json`: le
allocazioni degli ultimi 8 giorni). I totali di ogni giorno sono quelli che il monitor segna a ogni giro. Il risultato si
divide per il valore degli AERO in stake al prezzo di adesso. Il 30 dicembre 2026, sulle 3.880 posizioni con almeno
10.000 voti, la differenza dal libro del monitor sulle ultime 24 ore era dello 0,1% (tipica) e sotto lo 0,3% per nove su
dieci (`tests/hours.py`).

Gli APR di una pool che stai per votare seguono la stessa strada: ora per ora, quanto ha pagato diviso tra i voti che aveva
allora, senza i tuoi, e quelli che ci metteresti. Le volte che l'hai già votata vengono dal motore (`stays.py`), che ha
35 giorni di voti di tutte le posizioni e gli incassi orari di ogni pool; quelle dell'ultima settimana la pagina le
ricava dai propri conti. Su 8.555 permanenze i due conti differiscono di solito dello 0,9% (`tests/visits.py`).

La classifica ordina gli stakes per quanto ha reso ogni voto allocato, sulle stesse 24, 48 e 168 ore dell'APR: la calcola
il motore (`stays.py`, funzione `ranking`) con ore e giorni del monitor, e con lo storico orario per le 48 ore e per il
giorno in cui comincia la settimana. Contare i giorni di calendario, come fa la pagina Monitor, sposta anche centinaia di
posti. Chi ha reso lo stesso ha lo stesso posto; chi vota da meno di metà del periodo non c'è. Il primo gennaio 2027, sui
777 stakes con almeno 100 mila sAERO, i posti erano a 1 di distanza tipica da quelli degli APR della pagina, sui 3.900 con
almeno 10 mila a 5, 6 e 7 (`tests/places.py`).

Il posto delle divisioni in verifica viene dalla stessa classifica, rifatta per le ore di ognuna (`stays.py`, `Crowd`): che
cosa ha reso ora per ora ogni voto degli stakes grandi, con le pool e i voti di allora, contro quello che ha reso un voto
della divisione. Nella tabella c'è quello di mezzo: metà delle volte è andata meglio, metà peggio. Rifatto con i conti
della pagina su 39 divisioni in corso, il posto è lo stesso o quasi: di solito a 1 di distanza su 776, una volta a 24.

## I file

| File | Contenuto |
|---|---|
| `engine/` | Il calcolo. `python -m engine.run --out out` dopo un giro del monitor |
| `engine/seed.npz` | Storico orario dal 7 novembre 2026 e prove passate: serve solo al primo avvio, o se `engine.npz` si perde |
| `site/index.html` | La pagina: un file solo, senza librerie. Contiene la stessa divisione di `allocate.py` in JavaScript e i conti delle LP di `monitor.html` (blocco `liquidity`, uguale nei due file: lo controlla `tests/lp.js`) |
| `tests/test_allocate.py` | La divisione è davvero la migliore: la confronta con una ricerca completa su 250 mercati a caso |
| `tests/parity.py` | La pagina e il motore danno la stessa divisione |
| `tests/places.py` | I posti in classifica, degli stakes e delle divisioni in verifica, tornano con i conti della pagina |
| `tests/visits.py` | Quanto ha reso una pool le volte che l'hai votata: i conti della pagina tornano con quelli del motore |
| `tests/hours.py` | Gli incassi ora per ora della pagina tornano con il libro del monitor |
| `tests/check.py` | Il controllo di ogni ora: i conti tornano, e le stesse divisioni fatte senza rendono meno |
| `tests/lp.js` | Le LP: dalle ricevute di un wallet finto i conti tornano con quelli a mano, e così il testo di DeBank |
| `tests/limits.py` | Quale limite per pool e quante pool rendono di più: la tabella qui sopra, rifatta con i dati di adesso |
| `tests/learn.py` | Quello che impara dalle prove, quando riallocare e gli stake uno alla volta: i conti tornano, e quanto avrebbe aggiunto sul passato |
| `monitor/`, `site/monitor.html` | Raccolta dei dati e pagina Monitor: [docs/MONITOR.md](docs/MONITOR.md) |

Sul ramo `data`, a ogni giro: `alloc.json` (quello che legge la pagina), `alloclog.json` (le previsioni degli ultimi
giorni, per confrontare una posizione con quello che ci si aspettava), `stays/` (quanto ha reso a ogni
posizione ogni pool che ha votato, 35 giorni, e i posti in classifica), `last/` (quanto ha incassato ogni posizione in
ognuna delle ultime 12 ore e in quella in corso, e quanto il voto medio: poco da scaricare, per i widget), `engine.npz`
(lo storico del motore, 75 giorni) ed `engine.log`. Se il motore si ferma con un errore, il monitor pubblica lo stesso e la pagina avvisa che i dati sono fermi.

Prima di cambiare la divisione, in Python o nella pagina:

```bash
pip install -r requirements.txt
python tests/test_allocate.py
python tests/parity.py            # serve node
node tests/lp.js
python tests/hours.py CARTELLA    # i file del ramo data
python tests/visits.py CARTELLA
python tests/places.py CARTELLA
python tests/check.py CARTELLA    # una decina di minuti
python tests/learn.py CARTELLA    # una decina di minuti
python tests/limits.py CARTELLA   # una decina di minuti, poi un po' di più ogni settimana di storico
```

Il repository è pubblico: indirizzi, numeri delle posizioni e token stanno solo sul dispositivo o nei secret, mai nei
file. Non è una consulenza finanziaria.
