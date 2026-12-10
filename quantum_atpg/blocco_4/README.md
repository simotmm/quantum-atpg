# Blocco 4: stima delle risorse

Questa cartella implementa il **Blocco 4**: stima per iterazione i qubit, le porte, il T-count e la profondità di Grover e delle tre monete del Blocco 3. La pipeline usa i miter ATPG reali generati da Rust, riutilizza l'analisi dei test cube del Blocco 2 e verifica esplicitamente i due esiti descritti in B.5.4.

Il default analizza C17 e tutti i suoi fault, compila i circuiti con Qiskit entro la soglia configurata e stampa il resoconto, compresi **ESITO MINIMO** ed **ESITO POSITIVO**. Scrive inoltre un JSON completo in `risultati/`.

## 1. Avvio

Da PowerShell:

```powershell
cd C:\Users\Studio\Desktop\tesi\quantum_atpg\blocco_4
py -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
cd C:\Users\Studio\Desktop\tesi\atpg\atpg_rust
cargo test
cd C:\Users\Studio\Desktop\tesi\quantum_atpg\blocco_4
.\venv\Scripts\python.exe .\run_pipeline4.py
```

Il comando senza argomenti usa il benchmark C17, analizza tutti i fault e stima tutte e tre le varianti. Per un benchmark o fault specifico:

```powershell
.\venv\Scripts\python.exe .\run_pipeline4.py 17 1
.\venv\Scripts\python.exe .\run_pipeline4.py 432
.\venv\Scripts\python.exe .\run_pipeline4.py C:\percorso\circuito.bench
```

Opzioni:

| Argomento | Default | Funzione |
|---|---:|---|
| `benchmark` | `17` | Numero ISCAS o percorso a un file `.bench` |
| `fault` | tutti | Fault numerato da 1; se omesso li analizza tutti |
| `--max-walk-inputs` | `12` | Sopra questa dimensione non simula i walk; resta disponibile la stima delle risorse |
| `--max-steps` | `100` | Numero di iterazioni Grover che definisce il budget di confronto |
| `--max-compile-inputs` | `6` | Compila con Qiskit fino a questa dimensione; oltre usa il modello logico documentato sotto |
| `--loop-weight` | `1.0` | Peso del loop della moneta lackadaisical |
| `--rotation-precision` | `1e-8` | Precisione usata per stimare il T-count delle rotazioni `RY`/`RZ` |
| `--output-dir` | `blocco_4/risultati` | Directory per il JSON |

Un run su un solo fault produce un report parziale: l'**esito minimo** resta `INCOMPLETO` se non copre tutti i fault del circuito.

## 2. Modello circuitale

Per un fault, sia \(C\) il circuito corretto e \(C_f\) quello guasto. Il miter calcola il predicato

$$
g_f(x)=\bigvee_{j=1}^{q}\left(C_j(x)\oplus C_{f,j}(x)\right),
\qquad
S_f=\{x:g_f(x)=1\}.
$$

Il runner legge da Rust il solo miter e ottiene gli assegnamenti di rilevamento tramite Grover iterativo seguito, se necessario, da una scansione esaustiva degli input residui con il circuito-oracolo reversibile. La scansione può richiedere \(O(2^L)\) interrogazioni: è utile per fissare l'insieme di riferimento ma non è una ricerca quantistica con speedup. Da questi dati determina la rilevabilità (`detectable`/`undetectable`) e misura \(L\), \(K=|S_f|\), i test cube massimali e la geometria delle soluzioni. Per ogni fault costruisce quindi un circuito di **una iterazione completa**:

* **Grover**: compute/mark/uncompute del miter e diffusore sul registro di posizione;
* **SKW**: miter reversibile, moneta uniforme, marcatura del vertice soluzione e shift flip-flop;
* **Lackadaisical**: moneta pesata con la direzione loop, correzione della marcatura e shift con loop fermo sul vertice;
* **Statica SCOAP**: riflessione sulla moneta pesata con i costi SCOAP del miter, correzione della marcatura e shift;
* **Guidata**: moneta dipendente dalla posizione costruita dalla tabella dei pesi del Blocco 3, correzione della marcatura e shift.

Per SKW standard la moneta e la marcatura implementano

$$
C_F=G_C\otimes(I_P-\Pi_F)-I_C\otimes\Pi_F,\qquad U_F=S\,C_F,
\quad G_C=2|s_C\rangle\langle s_C|-I_C.
$$

Non si applica quindi un semplice phase oracle alla posizione lasciando invariata la moneta: la correzione controllata realizza \(-I_C\) sui vertici marcati, come richiesto da `b.txt`. Per le varianti, \(G_C\) è sostituita dalla riflessione della rispettiva moneta; l'esattezza unitaria non è dedotta dalle stime SKW.

L'oracolo condiviso compila il miter nella CNF di Tseitin del predicato di rilevazione. Le variabili ausiliarie dei gate e degli XOR sono calcolate reversibilmente, non aggiunte al registro di ricerca; la clausola della differenza d'uscita determina la marcatura. La compilazione e la stima analitica usano lo stesso insieme di gate ausiliari, inclusa l'espansione degli XOR con più di due ingressi.

Per le varianti di walk, la logica della marcatura segue la dinamica simulata nel Blocco 3: la riflessione della moneta viene applicata ai vertici e, dove il miter rileva il fault, la correzione produce la moneta \(-I\). Il flag dirilevamento è calcolato e poi annullato; il registro delle ancilla del miter resta pulito alla fine del passo.

Le monete pesate sono rappresentate da una preparazione di stato \(A\) e dalla riflessione \(A(2|0\rangle\langle0|-I)A^\dagger\). Lo shift controlla l'inversione del bit di posizione sul codice binario della direzione. La direzione loop non modifica il registro di posizione.

## 3. Compilazione e interpretazione dei costi

Con \(L\leq\texttt{--max-compile-inputs}\), `circuit_compilation.py` costruisce i circuiti completi e li compila con Qiskit (`optimization_level=0`) nella basis:

```text
h, t, tdg, s, sdg, x, z, cx, ry, rz
```

Il report include il numero di qubit e porte, il T-count, la profondità del circuito compilato e i conteggi delle singole porte. Per la provenienza delle soluzioni riporta `solution_source`, il numero di interrogazioni in `quantum_enumeration` e il tempo di enumerazione; questi costi non sono inclusi nel confronto per iterazione a budget T uguale. Le porte Clifford+T `t`/`tdg` del circuito compilato sono contate esattamente. Le rotazioni arbitrarie `ry`/`rz` restano esplicite nella basis e il loro costo è stimato separatamente:

$$
T_{\epsilon}=\left\lceil3\log_2(1/\epsilon)\right\rceil
\quad\text{per ogni `RY` o `RZ`.}
$$

Con \(\epsilon=10^{-8}\), la stima è di 80 T per rotazione. Il T-count totale riportato è la somma delle porte `t`/`tdg` effettive e di questa stima. Il T-depth è un limite seriale prudenziale: T/TDG compilate più il costo stimato delle rotazioni. La profondità `compiled_depth`, invece, è quella della compilazione Qiskit nella basis mista indicata sopra; non è una schedulazione hardware fault-tolerant.

Per circuiti con \(L\) oltre `--max-compile-inputs`, il report segnala `analytical_logical_estimate`: usa porte logiche reversibili, senza materializzare o compilare il circuito completo. In questo modello un MCX con \(k\geq2\) controlli è stimato come \(2k-3\) Toffoli con \(k-2\) ancilla pulite riutilizzabili; ogni Toffoli vale 7 T e T-depth 3. X e CX sono trattate come Clifford. La stessa stima di sintesi si applica alle rotazioni.

La moneta guidata dipende dalla posizione: il circuito compilato contiene una riflessione selezionata per ciascuno dei \(2^L\) vertici e la relativa correzione controllata dal flag di rilevamento. Il suo costo cresce quindi rapidamente con \(L\), a differenza dei risultati della simulazione di stato, che usa le monete come operatori numerici. Il modello non presume che la tabella sia comprimibile in un circuito più piccolo.

Le stime includono:

* i qubit di posizione, moneta e ancilla pulite del miter;
* compute, confronto delle uscite, marcatura, uncompute e shift o diffusore;
* la sintesi della moneta e la relativa selezione per vertice, quando presente.

Non includono preparazione dello stato iniziale, misure, routing su una topologia hardware, error correction o rumore. Non sono benchmark di hardware quantistico. Un T-count di rotazioni è una stima dipendente dalla precisione, non un conteggio di porte T generato da un sintetizzatore fault-tolerant.

## 4. Confronto a costo uguale

Il numero di iterazioni da solo non rende confrontabili un passo di walk e un'iterazione di Grover. Il runner usa il T-count stimato per passo come metrica primaria. Con `--max-steps = T`, il budget comune per ogni fault è

$$
B_T=T\,T_{\mathrm{Grover}},
\qquad
t_A=\min\left(T,\left\lfloor\frac{B_T}{T_A}\right\rfloor\right),
$$

dove \(T_A\) è il T-count stimato per passo dell'algoritmo \(A\). Per ogni curva di probabilità si confronta il massimo osservato da \(t=0\) a \(t_A\).

Il confronto usa le curve SKW, Grover e delle tre monete calcolate sulla stessa istanza e sullo stesso insieme di assegnamenti, ottenuto con la procedura di enumerazione descritta sopra. Le probabilità dei walk sono simulazioni numeriche di ampiezze; le risorse sono stimate/compilate separatamente. Il confronto a budget uguale misura il costo per passo e non include il costo della ricerca o dell'enumerazione usata per conoscere $K$ e $S_f$.

Se il T-count della baseline Grover è zero, il confronto a budget uguale non è definito e il report usa `unavailable_zero_grover_t_count`. Se una variante ha T-count zero ma Grover ne ha uno positivo, tutti i passi disponibili della variante rientrano nel budget.

Una variante migliora in modo misurabile SKW se la sua probabilità massima a budget T uguale è superiore di più di \(10^{-9}\). La verifica di un vantaggio su Grover è riportata separatamente; il README e l'output non estendono un risultato su un singolo fault a una classe di guasti.

## 5. Esiti di B.5.4
Il runner espone entrambi gli esiti in JSON e a schermo.

### Esito minimo
Il criterio è completo quando, per tutti i fault del benchmark:

1. Rust fornisce il miter; il Blocco 3 trova tutti gli assegnamenti con Grover iterativo e, se necessario, completamento esaustivo tramite l'oracolo reversibile (fino a \(2^L\) interrogazioni);
2. viene caratterizzato l'insieme dei test cube e la baseline SKW/Grover;
3. sono stimate tutte e tre le varianti di moneta.

L'output indica anche se la baseline misurata è negativa a parità di T-count: conta i fault in cui SKW è sotto, sopra o alla pari con Grover. Le categorie `RAGGIUNTO/INCOMPLETO` descrivono la completezza dell'evidenza, mentre `NEGATIVO/MISTO/PARITA'` descrivono il risultato numerico della baseline.

### Esito positivo

Si verifica se **almeno una** variante di moneta del Blocco 3 (lackadaisical, statica SCOAP o guidata dai mismatch) supera SKW a parità di budget T su almeno un fault. L'output elenca separatamente i fault migliorati da ciascuna variante. Evidenzia inoltre la variante `guided` in senso stretto, così che un risultato ottenuto con la moneta lackadaisical o statica non venga attribuito alla moneta guidata dai mismatch.

Un eventuale superamento di Grover è riportato separatamente. Per segnalare evidenza su più fault, la tabella JSON elenca le varianti che superano Grover su almeno due fault dello stesso benchmark; questo non equivale a una generalizzazione a tutti i circuiti o a una classe ATPG più ampia.


## 6. Pipeline e corrispondenza col codice

Per ogni fault:

1. `run_pipeline3.get_benchmark` risolve il benchmark; `load_fault_exports` ottiene da Rust il miter e gli assegnamenti tramite Grover iterativo più eventuale scansione esaustiva degli input residui.
2. `enumerate_test_cubes` e `analyze_solution_geometry` riusano il Blocco 2.
3. Vengono ricalcolati SKW, Grover e le tre curve di moneta sugli stessi assegnamenti.
4. `estimate_fault_resources` costruisce una stima logica oppure `compile_fault_resources` assembla e transpila con Qiskit il passo completo.
5. `equal_t_budget_comparison` normalizza le curve per T-count; `classify_b54_outcomes` valuta i criteri B.5.4.
6. `run_pipeline4.py` scrive JSON e stampa il riepilogo.

| Funzione | File |
|---|---|
| CLI, caricamento fault, simulazioni e report | [`run_pipeline4.py`](./run_pipeline4.py) |
| Assemblaggio e transpile Qiskit dei circuiti | [`circuit_compilation.py`](./circuit_compilation.py) |
| Stima logica per istanze oltre il limite di compilazione | [`resource_estimation.py`](./resource_estimation.py) |
| Monete e dinamica del Blocco 3 | [`../blocco_3/guided_walks.py`](../blocco_3/guided_walks.py) |
| Miter reversibile condiviso | [`../blocco_1/miter_oracle.py`](../blocco_1/miter_oracle.py) |
| Test cube e SKW del Blocco 2 | [`../blocco_2/test_cube_analysis.py`](../blocco_2/test_cube_analysis.py), [`../blocco_2/skw_analysis.py`](../blocco_2/skw_analysis.py) |

## 7. Risultati di run completi 
### C17

Run di default: 16/16 fault, `max_steps=100`, `loop_weight=1`, `rotation_precision=1e-8`, Qiskit compilato per tutti i fault (\(L\leq5\)). I valori della tabella sono medie per singolo passo sulle 16 istanze. Il T-count include il costo stimato delle rotazioni `RY`/`RZ`.

| Algoritmo | Qubit medi | Porte compilate medie | T-count medio stimato | Profondità compilata media |
|---|---:|---:|---:|---:|
| Grover | 17.0 | 371.9 | 968.5 | 158.1 |
| SKW | 19.4 | 738.1 | 9065.8 | 372.8 |
| Lackadaisical | 20.0 | 1104.2 | 18225.0 | 639.6 |
| Moneta statica SCOAP | 19.4 | 870.1 | 11725.0 | 492.8 |
| Moneta guidata dai mismatch | 19.4 | 264028.6 | 6073669.1 | 163686.3 |

| Verifica B.5.4 | Esito C17 |
|---|---|
| Esito minimo, copertura e stime | **Raggiunto**: 16/16 fault, test cube e costi per tutte le varianti |
| Baseline SKW vs Grover a parità di T-count | **Negativa**: SKW sotto Grover su 16/16 fault |
| Migliora SKW a parità di T-count | **Sì**: lackadaisical sul fault 2; moneta statica sui fault 2, 6 e 10 |
| Variante guidata dai mismatch migliora SKW | **No, non osservato** sui 16 fault |
| Una moneta supera Grover a parità di T-count | **No** sui 16 fault |
| Una moneta supera Grover su almeno due fault | **No** |

Quindi l'esito positivo complessivo del Blocco 3 è raggiunto secondo il criterio operativo (almeno una variante migliora SKW), ma sul run C17 il miglioramento proviene dalle monete lackadaisical/statica, **non** da quella specificamente guidata dai mismatch. Nessuna variante supera Grover a parità di T-count.

Il report integrale con i dati per fault, le curve confrontate e i conteggi di porta è [`risultati/c17_to_iscas89_atlanta_all_blocco4.json`](./risultati/c17_to_iscas89_atlanta_all_blocco4.json).


### Varianti generate a partire da C17 
Circuiti di dimensioni simili.

#### C16

Run completo: 17/17 fault, `max_steps=100`, `loop_weight=1`, `rotation_precision=1e-8`, Qiskit compilato per tutti i fault (\(L\leq5\)). I valori della tabella sono medie per singolo passo sulle 17 istanze. Il T-count include il costo stimato delle rotazioni `RY`/`RZ`.

| Algoritmo | Qubit medi | Porte compilate medie | T-count medio stimato | Profondità compilata media |
|---|---:|---:|---:|---:|
| Grover | 16.9 | 350.2 | 974.5 | 153.5 |
| SKW | 19.3 | 705.9 | 8748.3 | 360.5 |
| Lackadaisical | 19.9 | 1078.2 | 18091.5 | 629.5 |
| Moneta statica SCOAP | 19.3 | 835.8 | 11364.9 | 478.2 |
| Moneta guidata dai mismatch | 19.3 | 251117.9 | 5740872.2 | 155927.2 |

| Verifica B.5.4 | Esito C16 |
|---|---|
| Esito minimo, copertura e stime | **Raggiunto**: 17/17 fault, test cube e costi per tutte le varianti |
| Baseline SKW vs Grover a parità di T-count | **Mista**: SKW sotto su 15 fault, sopra su 2 |
| Migliora SKW a parità di T-count | **Sì**: lackadaisical sul fault 11; moneta statica sui fault 1, 2 e 10 |
| Variante guidata dai mismatch migliora SKW | **No, non osservato** sui 17 fault |
| Una moneta supera Grover a parità di T-count | **Sì**: lackadaisical e statica sui fault 8 e 9 |
| Una moneta supera Grover su almeno due fault | **Sì**: lackadaisical e statica, entrambe su 2 fault |

L'esito positivo è raggiunto per le varianti lackadaisical e statica, ma non per la moneta specificamente guidata dai mismatch. Lackadaisical e statica superano anche Grover sui fault 8 e 9 a parità di T-count.

Il report integrale con i dati per fault, le curve confrontate e i conteggi di porta è [`risultati/c16_to_iscas89_atlanta_all_blocco4.json`](./risultati/c16_to_iscas89_atlanta_all_blocco4.json).

#### C15

Run completo: 19/19 fault, `max_steps=100`, `loop_weight=1`, `rotation_precision=1e-8`, Qiskit compilato per tutti i fault (\(L\leq5\)). I valori della tabella sono medie per singolo passo sulle 19 istanze. Il T-count include il costo stimato delle rotazioni `RY`/`RZ`.

| Algoritmo | Qubit medi | Porte compilate medie | T-count medio stimato | Profondità compilata media |
|---|---:|---:|---:|---:|
| Grover | 16.7 | 310.1 | 1000.0 | 135.6 |
| SKW | 19.1 | 648.1 | 8229.1 | 314.2 |
| Lackadaisical | 19.7 | 1030.6 | 17882.1 | 592.7 |
| Moneta statica SCOAP | 19.1 | 749.2 | 10269.1 | 413.7 |
| Moneta guidata dai mismatch | 19.1 | 227012.9 | 5150181.7 | 141237.9 |

| Verifica B.5.4 | Esito C15 |
|---|---|
| Esito minimo, copertura e stime | **Raggiunto**: 19/19 fault, test cube e costi per tutte le varianti |
| Baseline SKW vs Grover a parità di T-count | **Mista**: SKW sotto su 16 fault, sopra su 2, pari su 1 |
| Migliora SKW a parità di T-count | **Sì**: lackadaisical sui fault 8, 9 e 11; moneta statica sui fault 1, 2, 7 e 10 |
| Variante guidata dai mismatch migliora SKW | **No, non osservato** sui 19 fault |
| Una moneta supera Grover a parità di T-count | **Sì**: lackadaisical e statica sui fault 1 e 2 |
| Una moneta supera Grover su almeno due fault | **Sì**: lackadaisical e statica, entrambe su 2 fault |

L'esito positivo è raggiunto per le varianti lackadaisical e statica, ma non per la moneta specificamente guidata dai mismatch. Entrambe le varianti superano anche Grover sui fault 1 e 2 a parità di T-count.

Il report integrale con i dati per fault, le curve confrontate e i conteggi di porta è [`risultati/c15_to_iscas89_atlanta_all_blocco4.json`](./risultati/c15_to_iscas89_atlanta_all_blocco4.json).

#### C14

Run completo: 19/19 fault, `max_steps=100`, `loop_weight=1`, `rotation_precision=1e-8`, Qiskit compilato per tutti i fault (\(L\leq5\)). I valori della tabella sono medie per singolo passo sulle 19 istanze. Il T-count include il costo stimato delle rotazioni `RY`/`RZ`.

| Algoritmo | Qubit medi | Porte compilate medie | T-count medio stimato | Profondità compilata media |
|---|---:|---:|---:|---:|
| Grover | 17.0 | 290.1 | 679.5 | 130.6 |
| SKW | 19.6 | 753.8 | 11767.0 | 407.8 |
| Lackadaisical | 20.0 | 1063.4 | 19225.7 | 667.3 |
| Moneta statica SCOAP | 19.6 | 875.1 | 14209.9 | 534.1 |
| Moneta guidata dai mismatch | 19.6 | 365959.6 | 8697559.1 | 224750.8 |

| Verifica B.5.4 | Esito C14 |
|---|---|
| Esito minimo, copertura e stime | **Raggiunto**: 19/19 fault, test cube e costi per tutte le varianti |
| Baseline SKW vs Grover a parità di T-count | **Mista**: SKW sotto su 12 fault, sopra su 4, pari su 3 |
| Migliora SKW a parità di T-count | **No, non osservato**: nessuna variante migliora SKW sui 19 fault |
| Variante guidata dai mismatch migliora SKW | **No, non osservato** sui 19 fault |
| Una moneta supera Grover a parità di T-count | **Sì**: lackadaisical e statica sui fault 1, 2, 3 e 4 |
| Una moneta supera Grover su almeno due fault | **Sì**: lackadaisical e statica, entrambe su 4 fault |

L'esito positivo rispetto a SKW non è osservato. Lackadaisical e moneta statica superano tuttavia Grover sui primi quattro fault a parità di T-count; questo risultato è riportato separatamente e non cambia la classificazione positiva rispetto al criterio basato sul miglioramento di SKW.

Il report integrale con i dati per fault, le curve confrontate e i conteggi di porta è [`risultati/c14_to_iscas89_atlanta_all_blocco4.json`](./risultati/c14_to_iscas89_atlanta_all_blocco4.json).

### Conclusioni generali a fronte dei risultati

I run completi raggiungono l'esito minimo per tutti e tre i circuiti. Per C16 e C15, l'esito positivo rispetto a SKW è raggiunto dalle varianti lackadaisical e statica SCOAP; per C14 non è osservato alcun miglioramento su SKW. In tutti e tre i circuiti la moneta guidata dai mismatch non migliora SKW. Le varianti lackadaisical e statica superano Grover su almeno due fault in ciascun circuito, ma questo confronto è distinto dal criterio di esito positivo basato su SKW.

La moneta guidata dai mismatch comporta il costo medio maggiore in tutti i report, con un numero di porte e un T-count molto superiori alle altre varianti. I report completi per C16, C15 e C14 restano consultabili nei rispettivi JSON collegati sopra; le medie non sostituiscono i risultati individuali per fault.
