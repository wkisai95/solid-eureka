# Allocatore sAERO

Dice quanto rendono davvero i tuoi sAERO, ora per ora, e come dividere i voti tra le pool di Aero per incassare di più
nelle prossime 47 ore, cioè per tutto il tempo in cui un'allocazione resta bloccata. Tiene il conto di quanto ci prende,
e segue le tue pool LP.

- Pagina: <https://wkisai95.github.io/solid-eureka/> (la stessa che apre l'app Android)
- Dati nuovi ogni 15 minuti circa, da tutte le reti di Aero: Base, OP, Ethereum, Arbitrum, Ink, Robinhood, Arc, Elysium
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
   incentivi sono quelli già in programma.
4. **La divisione** (`allocate.py`). La migliore entro i limiti: l'ultimo voto rende uguale in ogni pool. Con `p` gli
   incassi attesi di una pool, `o` i voti degli altri e `x` i tuoi, incassi `p·x/(o+x)`: per un gruppo di pool la
   soluzione è una formula, e la ricerca prova quali pool mettere nel gruppo. Percentuali intere; una rete in più entra
   solo se aggiunge almeno 2 $.
5. **La verifica** (`track.py`). Ogni 3 ore il motore scrive che cosa farebbe con 1, 2, 3, 5, 8, 10, 15 e 20 pool e
   quanto si aspetta. Quando le 47 ore sono finite lo confronta con quello che quei voti hanno incassato davvero. La
   pagina mostra il confronto, e il rapporto degli ultimi 30 giorni corregge le stime nuove.

## Quanto ci prende

Prove rifatte sullo storico, 47 ore alla volta, dal 30 novembre al 27 dicembre 2026, con 381.000 voti. Ogni previsione usa
solo i dati che c'erano in quel momento, e un modello imparato solo sui giorni prima.

| | Stimato | Incassato | Meno del voto medio | Stima entro il 25% |
|---|---|---|---|---|
| 1 pool | 232 $ | 219 $ | 23% delle volte | 71% |
| 3 pool | 244 $ | 232 $ | 21% | 51% |
| 8 pool (come parte la pagina) | 260 $ | **248 $** | 10% | 63% |
| 15 pool | 270 $ | 256 $ | 3% | 63% |
| Radar di prima | 342 $ | **225 $** | 28% | 47% |
| Voto medio di Aero | | 172 $ | | |

Le impostazioni del modello (le due memorie, il punto oltre cui l'eccesso sparisce) sono state scelte guardando gli
stessi giorni, quindi dal vivo ci si può aspettare qualcosa di meno. I risultati veri si aggiungono da soli nella pagina,
in «Quanto ci prende». Circa metà dell'errore che resta viene dal mercato intero: nessuno sa quante fee farà Aero nei
prossimi due giorni.

## La pagina

Quattro sezioni, dalla barra in basso. La grafica è una pista d'atterraggio vista dall'alto: vernice bianca sull'asfalto
per quello che è successo, giallo per quello che è tuo, blu per tutti gli altri.

- **sAERO**. A schermo, una riga per stake: l'APR effettivo nelle ultime 24 ore, 48 ore e 7 giorni e il posto in
  classifica nelle 24 ore e nei 7 giorni, tra gli stakes con almeno 10 mila sAERO. Toccando la riga escono la classifica
  anche tra quelli sopra i 100 mila e i dettagli ora per ora: una luce per ognuna delle 168 ore, le ore di ogni giorno con incassi,
  APR e voto medio di Aero, ogni ora pool per pool (quanto ha pagato la pool, a quanti voti, la tua parte), quanto ha
  reso ogni scelta degli ultimi 7 giorni. Sotto, le **prossime 47 ore**: quanto fai restando e quanto spostando, le
  opzioni, la divisione dei voti, quante pool usare. Consiglia di spostare solo se il guadagno atteso è almeno del
  15%, perché spostando resti bloccato altre 47 ore. «Segui senza votare» salva la divisione di adesso e dopo 47 ore
  dice quanto avrebbe reso.

  Ogni pool della divisione dice l'APR che i tuoi voti avrebbero preso lì nelle ultime 24 ore, 48 ore e 7 giorni, e quanto
  ti ha reso l'ultima volta che ci sei stato. Toccandola escono 1, 6 e 12 ore, la stima, il grafico ora per ora con il
  voto medio di Aero, i numeri di ogni ora e tutte le volte che l'hai votata negli ultimi 35 giorni. Con la ✕ una pool esce
  e la divisione si ricalcola senza di lei; le scartate si rimettono da sotto l'elenco.
- **LP**. Le tue posizioni di liquidità, concentrate e basic, su tutte le reti: profitto con e senza rewards, impermanent
  loss, prezzi dei token, dove sta il prezzo nel range. Aggiorna da sola le posizioni già trovate; ne cerca di nuove
  solo quando lo chiedi. I conti sono gli stessi della pagina Monitor, spiegati in [docs/MONITOR.md](docs/MONITOR.md).
- **Pool**. Ricerca per token, rete o tipo («bluechip», «azioni» e «protocollo» trovano quei gruppi), ordine a scelta, e
  un tasto per escludere in blocco quello che la ricerca trova. Nel dettaglio ci sono anche i voti del protocollo e gli
  AERO alle LP per ogni $ di fee: si vedono, ma non entrano nel calcolo.
- **Verifica**. Quanto ci prende il calcolo, giorno per giorno, dopo 12 ore e dopo 47, e come funziona. Il controllo a 12
  ore è un avviso: dal 24 novembre al 28 dicembre 2026, con al massimo 8 pool, le divisioni che lì erano sotto il voto
  medio ci sono finite anche dopo 47 ore il 40% delle volte, le altre il 10%. Non corregge le stime, perché gli errori
  delle ultime ore o degli ultimi giorni non dicevano niente di quelli dopo (correlazione tra -0,14 e -0,02).

In **Opzioni** ci sono quelle principali del Radar. «Calcola sull'APR» mette al posto della previsione nuova la stima che
faceva lui: le fee delle ultime 48, 24, 12, 6 ore o dell'ultima, più gli incentivi programmati, con il tetto della media di
7 giorni, lo sconto delle fee fatte in poche ore, la concorrenza attesa, il peso del trend e il taglio dei picchi. I dati
arrivano dal monitor, gli stessi che leggeva il Radar (`engine/radar.py`): con le stesse opzioni la divisione è la stessa,
salvo qualche punto dove il calcolo nuovo riempie meglio. «Scarta le pool con APR instabile», il minimo, il massimo, le reti
e «Solo pool bluechip» valgono con tutte e due le stime. Dal 24 novembre al 28 dicembre 2026, ogni tre ore e con al massimo
8 pool, tolti i tre giorni in cui una pool sola ha reso dieci volte le altre, le finestre hanno preso tra 1,31 e 1,38 volte
il voto medio e la previsione nuova 1,39: differenze che non bastano a dire che una sia migliore.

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

La classifica ordina gli stakes per quanto ha reso ogni voto allocato, sulle stesse 24 e 168 ore dell'APR: la calcola il
motore (`stays.py`, funzione `ranking`) con ore e giorni del monitor, e con lo storico orario per il giorno in cui
comincia la settimana. Contare i giorni di calendario, come fa la pagina Monitor, sposta anche centinaia di posti. Chi ha
reso lo stesso ha lo stesso posto; chi vota da meno di metà del periodo non c'è. Il 30 dicembre 2026, su 3.900 stakes, i
posti erano a 6 (24 ore) e 12 (7 giorni) di distanza tipica da quelli degli APR della pagina (`tests/places.py`).

## I file

| File | Contenuto |
|---|---|
| `engine/` | Il calcolo. `python -m engine.run --out out` dopo un giro del monitor |
| `engine/seed.npz` | Storico orario dal 7 novembre 2026 e prove passate: serve solo al primo avvio, o se `engine.npz` si perde |
| `engine/soon.json` | I controlli a 12 ore rifatti sullo storico: serve solo finché `engine.npz` non ne ha di suoi |
| `site/index.html` | La pagina: un file solo, senza librerie. Contiene la stessa divisione di `allocate.py` in JavaScript e i conti delle LP di `monitor.html` (blocco `liquidity`: una correzione va fatta in tutti e due) |
| `tests/test_allocate.py` | La divisione è davvero la migliore: la confronta con una ricerca completa su 250 mercati a caso |
| `tests/parity.py` | La pagina e il motore danno la stessa divisione |
| `tests/places.py` | I posti in classifica tornano con gli APR della pagina |
| `tests/visits.py` | Quanto ha reso una pool le volte che l'hai votata: i conti della pagina tornano con quelli del motore |
| `tests/hours.py` | Gli incassi ora per ora della pagina tornano con il libro del monitor |
| `monitor/`, `site/monitor.html` | Raccolta dei dati e pagina Monitor: [docs/MONITOR.md](docs/MONITOR.md) |

Sul ramo `data`, a ogni giro: `alloc.json` (quello che legge la pagina), `alloclog.json` (le previsioni degli ultimi
giorni, per confrontare una posizione con quello che ci si aspettava), `stays/` (quanto ha reso a ogni
posizione ogni pool che ha votato, 35 giorni, e i posti in classifica), `engine.npz` (lo storico del motore, 75 giorni) ed `engine.log`. Se il motore si ferma con un errore, il monitor pubblica lo stesso e la pagina avvisa che i dati sono fermi.

Prima di cambiare la divisione, in Python o nella pagina:

```bash
pip install -r requirements.txt
python tests/test_allocate.py
python tests/parity.py            # serve node
python tests/hours.py CARTELLA    # i file del ramo data
python tests/visits.py CARTELLA
python tests/places.py CARTELLA
```

Il repository è pubblico: indirizzi, numeri delle posizioni e token stanno solo sul dispositivo o nei secret, mai nei
file. Non è una consulenza finanziaria.
