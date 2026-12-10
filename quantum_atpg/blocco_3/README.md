# Blocco 3: quantum walk con monete guidate

Questa cartella implementa il **Blocco 3** del piano di lavoro: confronta tre modifiche al quantum walk coined sull'ipercubo usando i miter ATPG reali:

1. walk **lackadaisical**, con una direzione di loop pesata;
2. walk con **moneta statica pesata**, con priorita' derivate da **SCOAP**;
3. walk con **moneta dipendente dalla posizione**, guidata dai mismatch
   d'uscita del miter.

Ogni variante viene confrontata, sulla stessa finestra temporale, con il walk SKW del Blocco 2 e con la probabilita' teorica esatta di Grover. Il report include inoltre un baseline WalkSAT sulla CNF del miter. La simulazione quantistica è una propagazione classica dello stato di ampiezza: non esegue un circuito su hardware quantistico.

## 1. Specifica e scelte operative

La descrizione qualitativa delle tre varianti non fissa il peso del loop, la formula di aggregazione dei valori SCOAP o una regola numerica per trasformare i bit del miter in pesi direzionali. Per rendere il codice riproducibile, questo Blocco definisce tali scelte in modo esplicito:

| Variante moneta | Scelta operativa in questo codice |
|---|---|
| Lackadaisical | Loop weight $\ell=1$ come default, modificabile da CLI |
| Statica pesata | SCOAP su entrambi i circuiti; peso inversamente proporzionale alla media di `CC0`, `CC1` e `CO` |
| Guidata | Il segnale è il numero di uscite discordanti tra circuito corretto e guasto; ogni direzione riceve un bias in base al suo incremento sul vicino |

Queste regole sono una **operazionalizzazione** delle varianti proposte, non formule numeriche prescritte da `b.txt`. Non vengono interpretate come evidenza di un miglioramento: l'output misura il risultato sulle istanze analizzate e può mostrare un esito negativo. L'analisi SKW standard del Blocco 2 resta il riferimento teorico; le tre monete sono varianti euristiche e non ereditano automaticamente le sue stime secolari.

## 2. Avvio

Da PowerShell, prepara l'ambiente e verifica Rust:

```powershell
cd C:\Users\Studio\Desktop\tesi\quantum_atpg\blocco_3
py -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
cd C:\Users\Studio\Desktop\tesi\atpg\atpg_rust
cargo test
```

Il comando senza argomenti usa C17, analizza tutti i fault ed esegue tutte e
tre le varianti:

```powershell
cd C:\Users\Studio\Desktop\tesi\quantum_atpg\blocco_3
.\venv\Scripts\python.exe .\run_pipeline3.py
```

Produce tre JSON, uno per variante, e un quarto JSON con il confronto finale
nella cartella `blocco_3\risultati\`. Scrive inoltre il riepilogo a schermo.

Per eseguire una variante soltanto:

```powershell
.\venv\Scripts\python.exe .\run_pipeline3.py 17 1 --variant guided
.\venv\Scripts\python.exe .\run_pipeline3.py 17 1 --variant static_weighted
.\venv\Scripts\python.exe .\run_pipeline3.py 17 1 --variant lackadaisical
```

Il benchmark puo' essere indicato con il numero ISCAS convertito oppure con un percorso `.bench`. Il fault è numerato a partire da 1; se si omette, sono analizzati tutti i fault del circuito. Un fault non osservabile sulle uscite primarie è riportato esplicitamente.

## 3. Modello comune

Per il fault $f$, il miter confronta gli output del circuito corretto $C$ e del circuito guasto $C_f$. Gli ingressi sono quelli del cono ridotto:

$$
L=|\texttt{miter.good.inputs}|,\qquad N=2^L,\qquad
S_f=\{x:g_f(x)=1\},\qquad K=|S_f|.
$$

La marcatura SKW resta quella del Blocco 2:

$$
C_{\mathrm{walk}}(x)=
\begin{cases}
-I_C,&x\in S_f,\\
2|w_x\rangle\langle w_x|-I_C,&x\notin S_f,
\end{cases}
\qquad
U_f=S\,C_f.
$$

Per una moneta direzionale normalizzata $|w_x\rangle$, la moneta non marcata è una riflessione. Lo shift flip-flop muove il vertice nella direzione $d$:

$$
S|d,x\rangle=|d,x\oplus e_d\rangle.
$$

Nelle implementazioni numeriche lo stato viene memorizzato come ampiezze complesse `psi[x, d]`. Ogni iterazione applica la moneta locale, quindi lo shift; il report misura

$$
P_f(t)=\sum_{x\in S_f}\sum_d|\psi_t[x,d]|^2.
$$

Lo stato iniziale per le prime due varianti è uniforme sulle posizioni e preparato nello stato della moneta scelta. 
Per la moneta dipendente dalla posizione si usa invece la moneta uniforme SKW come stato iniziale comune, per non preparare gia' informazione specifica di ciascun vertice.

## 4. Variante lackadaisical

Si aggiunge un indice di moneta $d=L$ che rappresenta il cappio: il relativo shift lascia invariata la posizione. Il parametro $\ell>0$ è il peso del loop. Lo stato di moneta usato per la riflessione e per l'inizializzazione è

$$
|w_\ell\rangle=
\frac{1}{\sqrt{L+\ell}}
\left(\sum_{d=0}^{L-1}|d\rangle+\sqrt{\ell}|L\rangle\right).
$$

La moneta nei vertici non marcati è

$$
G_\ell=2|w_\ell\rangle\langle w_\ell|-I_{L+1}.
$$

Il loop viene shiftato su se stesso, mentre le altre $L$ direzioni eseguono $x\mapsto x\oplus e_d$. La CLI usa `--loop-weight 1` come default; valori diversi cambiano sia la riflessione sia la probabilita' iniziale sul loop.

## 5. Moneta statica pesata da SCOAP

Per ogni circuito (corretto e guasto) il codice calcola i costi SCOAP di controllabilita' `CC0`, `CC1` e osservabilita' `CO` sui fili del cono. Gli ingressi primari partono da `CC0=CC1=1`; le ricorrenze standard per porte `AND`/`OR` e le loro complementate, `NOT`/`BUF`, costanti e `XOR`/`XNOR` vengono applicate in ordine topologico. `CO` parte da zero alle uscite e viene propagato all'indietro, aggiungendo i costi dei valori non-controlling degli ingressi laterali.

Per un ingresso $d$, la difficolta' aggregata è la media dei sei valori `CC0`, `CC1`, `CO` dei due circuiti:

$$
D_d=\frac{1}{6}\sum_{C'\in\{C,C_f\}}
       \big(CC0_{C'}(d)+CC1_{C'}(d)+CO_{C'}(d)\big).
$$

Il peso e la moneta sono:

$$
\rho_d=\frac{1}{1+D_d},\qquad
w_d=\sqrt{\frac{\rho_d}{\sum_j\rho_j}},\qquad
G_C^w=2|w\rangle\langle w|-I_C.
$$

Lo stesso vettore $|w\rangle$ viene usato in ogni vertice e inizializzato sul registro moneta; dunque il walk libero mantiene lo stato prodotto uniforme sulle posizioni e $|w\rangle$ sulla moneta. Se una metrica SCOAP è infinita
per un ingresso strutturalmente non osservabile, il codice la sostituisce, solo per il calcolo dei pesi, con un valore finito maggiore del massimo osservato.

La definizione di `D_d` e la trasformazione inversa sono scelte di questo codice: il testo indica cono/SCOAP come fonte possibile dei pesi, ma non seleziona questa particolare aggregazione.

## 6. Moneta guidata dalla posizione

Il miter espone un bit di mismatch per ogni coppia di uscite. Per un assegnamento $x$, definiamo il numero classico di mismatch:

$$
m(x)=\sum_{j=1}^{q}[C_j(x)\ne C_{f,j}(x)].
$$

La condizione ATPG è $m(x)>0$. Per ogni vertice non marcato e direzione $d$, il punteggio direzionale scelto è:

$$
q_d(x)=1+\max\left(0,m(x\oplus e_d)-m(x)\right),\qquad
w_d(x)=\sqrt{\frac{q_d(x)}{\sum_rq_r(x)}}.
$$

Il termine unitario mantiene un peso non nullo anche nelle direzioni che non aumentano il numero di mismatch. Nei vertici marcati resta attiva la moneta $-I_C$ della ricerca SKW; la moneta guidata viene usata nei vertici non marcati. Le righe di `coin_states` sono normalizzate anche nei vertici marcati, sebbene in questi la riflessione sostituisca la moneta guidata.
Questa regola è una euristica locale riproducibile: non sono definite una funzione di costo o una regola per distribuire quantitativamente il bias. Per calcolare $m(x)$ e i punteggi dei vicini, il runner valuta il miter sull'intero spazio di input $2^L$; il costo della precomputazione è quindi esponenziale. Si usano i mismatch alle uscite del miter come segnali disponibili; non si afferma che siano clausole CNF o che il runner costruisca un circuito reversibile controllato per la moneta.

## 7. Baseline e confronto

Per ogni fault e nella stessa finestra $t=0,\ldots,T$ il report confronta:

- **Walk SKW**: simulazione `simulate_skw` riusata dal Blocco 2, con le   soluzioni reali del miter;
- **Grover**: probabilita' calcolata dalla formula esatta   $P_G(t)=\sin^2((2t+1)\theta)$, dove   $\theta=\arcsin\sqrt{K/N}$;
- **WalkSAT**: baseline classico. `walksat_baseline.py` costruisce una CNF Tseitin equivalente ai due circuiti e alla condizione che almeno un output differisca, poi esegue WalkSAT con assegnamento iniziale e scelte casuali riproducibili dal seed. Riporta successo, flip medi e numero di variabili e clausole CNF.

Il confronto quantistico riporta la massima probabilita' osservata entro `--max-steps`; non confronta le monete a parita' di costo in porte o T-count (verrà fatto nel blocco 4). Il risultato WalkSAT è riportato in termini di successo e flip classici: un flip WalkSAT non ha lo stesso costo di una iterazione quantistica.

## 8. Pipeline e corrispondenza col codice

Per ogni fault:

1. `get_benchmark` risolve il numero circuito o il percorso `.bench`.
2. `load_fault_exports` esporta da Rust solo il miter con `enumerate_solutions=False`, poi usa Grover iterativo seguito, se necessario, da una scansione esaustiva degli input residui tramite il circuito-oracolo reversibile per ottenere l'intero insieme dei test. Questa scansione può costare $O(2^L)$ interrogazioni e non è una ricerca quantistica con speedup; permette però di certificare l'insieme vuoto. Lo stesso miter e lo stesso insieme sono riutilizzati da tutte le varianti.
3. `enumerate_test_cubes` e `analyze_solution_geometry` riusano il Blocco 2 per riportare i cubi massimali e l'adiacenza delle soluzioni.
4. `_base_fault_report` calcola i baseline SKW, Grover e WalkSAT.
5. `main_lackadaisical`, `main_static_weighted` o `main_guided` esegue la rispettiva moneta e produce un report per variante.
6. Senza `--variant`, `main` chiama tutti e tre i main, scrive i tre report e genera il JSON di confronto.

| Operazione | Codice |
|---|---|
| Esportazione JSON del miter Rust | [`atpg_rust_bridge.py`](../blocco_1/atpg_rust_bridge.py) |
| Bit mismatch a ogni uscita | [`evaluate_miter_output_mismatches`](../blocco_1/miter_oracle.py) |
| Enumerazione test cube e grafo delle soluzioni | [`test_cube_analysis.py`](../blocco_2/test_cube_analysis.py) |
| Walk SKW e probabilita' di Grover | [`skw_analysis.py`](../blocco_2/skw_analysis.py), `run_pipeline3.py` |
| Stati coin, SCOAP e dinamica per le tre varianti | [`guided_walks.py`](./guided_walks.py) |
| Tseitin CNF e baseline WalkSAT | [`walksat_baseline.py`](./walksat_baseline.py) |
| CLI, tre funzioni `main_*`, JSON e riepiloghi | [`run_pipeline3.py`](./run_pipeline3.py) |

## 9. CLI, limiti e file JSON

Le opzioni principali sono:

| Argomento | Default | Significato |
|---|---:|---|
| `benchmark` | `17` | Numero ISCAS o percorso `.bench` |
| `fault` | tutti | Fault numerato da 1; se omesso li analizza tutti |
| `--variant` | tutte | `lackadaisical`, `static_weighted` o `guided` |
| `--loop-weight` | `1.0` | Peso $\ell$ del loop lackadaisical, positivo |
| `--max-walk-inputs` | `12` | Sopra questo $L$ salta i due quantum walk a vettore di stato; Grover analitico e WalkSAT restano calcolati |
| `--max-steps` | `100` | Orizzonte massimo comune per quantum walk e WalkSAT |
| `--walksat-trials` | `16` | Prove WalkSAT per fault |
| `--walksat-noise` | `0.2` | Probabilita' di scegliere un literal casuale nella clausola insoddisfatta |
| `--seed` | `0` | Seed per le prove WalkSAT (resa riproducibile) |
| `--output-dir` | `blocco_3/risultati` | Cartella dei report JSON |

Esempio per C17, fault 1, sola variante guidata:

```powershell
.\venv\Scripts\python.exe .\run_pipeline3.py 17 1 `
  --variant guided `
  --max-steps 100 `
  --walksat-trials 32 `
  --walksat-noise 0.2 `
  --seed 7
```

Senza `--variant`, per ogni selezione di fault vengono creati:

- `..._lackadaisical_blocco3.json`;
- `..._static_weighted_blocco3.json`;
- `..._guided_blocco3.json`;
- `..._comparison_blocco3.json`.

Ogni JSON di variante contiene configurazione, fault, esito di rilevabilità (`detectable`/`undetectable`), $L$, $N$, $K$, assegnamenti di rilevamento, test cube, geometria, metadati della moneta, probabilita' per iterazione, migliori probabilita' per walk e i baseline. `solution_source` e `quantum_enumeration` rendono espliciti i round Grover, le interrogazioni esaustive di completamento e il relativo tempo.
Il JSON `comparison` riassume la variante quantistica con probabilita' massima per fault, le probabilita' SKW/Grover e le statistiche WalkSAT.
Il riepilogo a schermo mostra i medesimi confronti principali.

Il completamento tramite scansione esaustiva dell'insieme dei test può richiedere fino a
$2^L$ interrogazioni. Il default di 12 ingressi è un limite pratico configurabile per la memoria e il tempo dei due quantum walk; sopra soglia i relativi campi riportano
`walk_input_limit`, mentre la formula di Grover e il baseline WalkSAT continuano a essere calcolati. 
La simulazione non include le ancilla del circuito reversibile del miter.

## 10. Test

Dalla cartella `blocco_3`:

```powershell
.\venv\Scripts\python.exe -m unittest discover -s .\tests -v
```

I test verificano normalizzazione e dinamica delle monete, orientamento del bias guidato, mismatch d'uscita, equivalenza della proiezione della CNF Tseitin al predicato ATPG e opzioni predefinite della CLI.
