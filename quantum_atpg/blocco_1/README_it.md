# Blocco 1: ATPG quantistico - guida operativa e implementazioni

## Parte I - Guida operativa

Questa parte descrive la pipeline del **Blocco 1**:

```text
netlist ISCAS (.bench)
    -> parser/DAG Rust
    -> lista dei fault
    -> fault selezionato e cono ridotto
    -> miter reversibile
    -> Grover e quantum walk SKW
    -> candidato campionato e verifica
```

Nel testo e nel codice il simbolo matematico $N$ indica la dimensione dello spazio di ricerca; nella CLI, invece, il primo argomento `17`, `432` o `880` identifica il benchmark ISCAS.

Il parser, la generazione dei fault, il DAG e la simulazione booleana sono riutilizzati da [`atpg_rust`](../../atpg/atpg_rust/README.md). Python adatta il JSON prodotto da Rust e costruisce l'oracolo quantistico; non ripete il parsing ISCAS o la simulazione ATPG.

### 1. Prerequisiti e avvio

Apri PowerShell e spostati nella cartella `blocco_1`:

```powershell
cd C:\Users\Studio\Desktop\tesi\quantum_atpg\blocco_1
```

Se non hai ancora creato l'ambiente Python:

```powershell
py -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

Verifica che Rust/Cargo sia disponibile e che il progetto Rust compili:

```powershell
cargo --version
cd C:\Users\Studio\Desktop\tesi\atpg\atpg_rust
cargo test
```

Il bridge esegue `cargo run` automaticamente. Il primo avvio puo' quindi
compilare il binario; gli avvii successivi riutilizzano la build locale.

### 2. Step della pipeline

1. **Caricamento e parsing**: Il comando Rust legge un file `.bench` nel formato ISCAS/Atalanta gia' gestito dal parser Rust e costruisce la `Netlist`.
2. **DAG e fault list**: Rust costruisce il DAG e genera la lista dei fault stuck-at, includendo i fault sul filo e quelli di ramo (`src->dst`).
3. **Selezione del fault**: Si sceglie un fault dalla lista. Il numero mostrato da `fault_list` parte da **1**; il comando miter e le funzioni Python richiedono l'indice a partire da **0**. Quindi `fault number 1` corrisponde a `fault_index=0`.
4. **Fault injection e cono**: Rust inietta il fault e individua le uscite primarie raggiungibili. Da queste risale il cono necessario per costruire i due circuiti del miter; gli ingressi primari non usati vengono esclusi dallo spazio di ricerca.
5. **Esportazione del miter**: Rust esporta in JSON i gate del circuito corretto e di quello guasto. Il filo stuck-at è rappresentato come una costante (`CONST0` o `CONST1`). Per un fault di ramo viene creato un filo proxy, cosi' il fault modifica solo il collegamento indicato.
6. **Assegnamenti di rilevamento (opzionale)**: Con `--enumerate-solutions`, il simulatore PPSFP Rust enumera gli ingressi del cono e restituisce quelli per cui le uscite differiscono. Senza il flag, Rust non esegue questa enumerazione e il campo JSON vale `null`.
7. **Oracolo quantistico**: [`miter_oracle.py`](./miter_oracle.py) sintetizza reversibilmente il calcolo dei due circuiti, gli XOR sulle uscite e l'OR finale. L'oracolo marca un assegnamento se il fault è rilevato.
8. **Ricerca**: [`grover.py`](./grover.py) applica Grover; [`qw_skw.py`](./qw_skw.py) applica il walk SKW e la marcatura sullo stato della moneta richiesto dall'algoritmo.

### Il miter

Per un fault selezionato $f$, il miter confronta il circuito corretto $C$ e quello con il fault $C_f$, applicando a entrambi lo stesso assegnamento $x$ agli ingressi del cono. Per ciascuna uscita confronta i valori con uno XOR e fa l'OR dei risultati:
$$
g_f(x)=\bigvee_{j=1}^{q}\left(C_j(x)\oplus C_{f,j}(x)\right).
$$

Se $g_f(x)=1$, almeno un'uscita è diversa e $x$ rileva il fault; se vale zero, quel pattern non lo rileva. Il miter è quindi il predicato booleano di rilevazione, non un algoritmo di ricerca e non la lista delle soluzioni.

#### Costruzione del miter
 Rust seleziona il fault, applica il fault injection e riduce i circuiti al cono; l'esportatore [`miter_export.rs`](../../atpg/atpg_rust/miter_export.rs) scrive in JSON i circuiti `good` e `faulty`, i rispettivi ingressi e uscite. Il bridge [`atpg_rust_bridge.py`](./atpg_rust_bridge.py) li ricostruisce come [`BooleanCircuit`](./miter_oracle.py#L84); [`run_pipeline.py`](./run_pipeline.py) passa lo stesso miter a Grover e QW SKW.

#### Funzionamento 
Python traduce il predicato in un oracolo reversibile con [`append_miter_phase_oracle`](./miter_oracle.py#L297): calcola i due circuiti in ancilla, confronta le uscite, applica la fase ai pattern rilevanti e annulla i calcoli temporanei. [`run_grover_miter`](./grover.py#L437) usa l'oracolo nell'iterazione seguita dal diffusore; SKW lo usa della moneta marcata tramite [`_applica_coin_marcata_skw_miter`](./qw_skw.py#L333), applicando la marcatura allo stato della moneta previsto dall'algoritmo. L'oracolo determina quali pattern sono soluzioni, mentre l'amplificazione e la misura sono compito di Grover o SKW.

Con $K$ ignoto, [`evaluate_miter_assignment`](./miter_oracle.py#L168) verifica classicamente un singolo pattern misurato (e SKW verifica anche i vicini a distanza 1); questa verifica non equivale a enumerare tutte le soluzioni. La lista completa
`solution_assignments` è prodotta da Rust solo con `--enumerate-solutions`: serve al ramo di analisi con $K$ noto, ma non è necessaria per costruire il miter o il suo oracolo.

L'enumerazione è disattivata per default per evitare una scansione classica esponenziale. Senza conoscere $K$, entrambi i runner applicano il calendario di Boyer: partono dall'intervallo $[0,m-1]$ con $m=1$, estraggono uniformemente $t$ e, se il candidato non è valido, aumentano $m$ fino al limite dell'algoritmo.
Il codice concretizza la versione di Boyer con crescita $m\leftarrow\lceil6m/5\rceil$. 
Per Grover il limite è $\lceil\sqrt{N}\rceil$; 
Per SKW è la stima di una soluzione isolata $\lceil(\pi/2)\sqrt{N/2}\rceil$. Dopo ogni misurazione il pattern è verificato classicamente; SKW controlla anche i suoi $L$ vicini a distanza 1, seguendo la procedura di ricerca implementata. Non c'è un limite al numero dei tentativi: la ricerca si ripete finchè trova un assegnamento che rileva il fault. Se $K=0$, non termina.

Senza enumerazione non vengono riportati $K$ e la probabilita' esatta di successo. Con `--enumerate-solutions` si abilita la modalita' esatta, utile per analisi e validazione su istanze piccole.
La simulazione statevector resta esponenziale: evitare l'enumerazione Rust non rende automaticamente praticabile un circuito quantistico grande, perchè contano anche le ancilla e il numero di gate.

### 3. Scegliere circuito e fault

I benchmark convertiti gia' presenti sono in [`benchmarks/converted_to_atlanta_iscas89`](../../atpg/atpg_rust/benchmarks/converted_to_atlanta_iscas89/):

| `N` | File `.bench` | Ingressi primari dell'intero circuito |
|---:|---|---:|
| 17 | `c17_to_iscas89_atlanta.bench` | 5 |
| 432 | `c432_to_iscas89_atlanta.bench` | 36 |
| 880 | `c880_to_iscas89_atlanta.bench` | 60 |

Per vedere la lista dei fault di un benchmark standard, dalla directory Rust:

```powershell
cargo run -- fault_list 17
cargo run -- fault_list 432
cargo run -- fault_list 880
```

Il comando stampa anche una lista salvata in `results/fault_lists`. Usa il numero mostrato nella lista come `fault number`; nel codice Python si sottrae 1 uno per ottenere `fault_index`.

Per provare direttamente l'esportazione JSON di un fault:
```powershell
cargo run -- miter_json "benchmarks\converted_to_atlanta_iscas89\c17_to_iscas89_atlanta.bench" 0
```

Il comando `miter_json` prende un **percorso `.bench`** e un indice fault **zero-based**.
Per calcolare anche la lista esatta delle soluzioni aggiungi
`--enumerate-solutions`:

```powershell
cargo run -- miter_json "benchmarks\converted_to_atlanta_iscas89\c17_to_iscas89_atlanta.bench" 0 --enumerate-solutions
```

Il limite di 20 ingressi si applica solo all'enumerazione opzionale; senza il flag Rust esporta il miter anche per coni piu' grandi.

Il JSON usa `format_version: 2` e distingue i due casi:

```json
"solution_assignments": null
```

significa che l'enumerazione non è stata eseguita; `[]` significa invece che l'enumerazione è stata eseguita e non ha trovato soluzioni. Il bridge continua ad accettare anche esportazioni `format_version: 1` che contengano `total_faults` e la lista.

### 4. Eseguire Grover e SKW su un `N` scelto dall'utente

Torna nella directory `quantum_atpg\blocco_1` ed esegui:

```powershell
cd C:\Users\Studio\Desktop\tesi\quantum_atpg\blocco_1
.\venv\Scripts\python.exe .\run_pipeline.py
```

L'enumerazione è disattivata per default. Per riprodurre le misure esatte e le liste riportate negli esempi, abilitala esplicitamente:

```powershell
.\venv\Scripts\python.exe .\run_pipeline.py 17 1 --enumerate-solutions
```

Lo script chiede il numero del circuito `N` e il numero del fault nella lista Rust se non sono forniti come argomenti. Per i benchmark standard cerca automaticamente `cN_to_iscas89_atlanta.bench`; se il file non esiste, chiede il percorso del file `.bench`. Il numero del fault inserito parte da 1: lo script lo converte nell'indice zero-based richiesto dal bridge.

Il bridge esporta una sola volta il miter e lo passa a Grover e SKW. Con il flag, Rust aggiunge anche la lista esatta delle soluzioni; senza flag i runner usano intervalli crescenti per scegliere $t$, misurano un candidato e lo verificano. SKW verifica inoltre i vicini a distanza 1. La ricerca continua finchè il candidato verificato rileva il fault; in quest'ultima odalita' la probabilita' di successo esatta non è disponibile.
 Il confronto tra Grover e SKW misura l'esecuzione completa dei rispettivi runner (costruzione dei circuiti, simulazioni statevector e post-processing) sul computer corrente.

Questi tempi sono risultati reali della simulazione CPU, ma non sono una misura del tempo di esecuzione su hardware quantistico né, da soli, una verifica dello speedup teorico: dipendono da CPU, software, dimensione del circuito e numero di simulazioni richieste dai runner. Il tempo Rust è riportato a parte e non entra nel rapporto Grover/SKW.

### 5. Esempi per il Blocco 1

#### C17 (`N = 17`)

File:

```text
atpg\atpg_rust\benchmarks\converted_to_atlanta_iscas89\c17_to_iscas89_atlanta.bench
```

Sul file attualmente presente, il primo elemento della lista è
`N23 /0`: usa `fault_number=1` nel prompt, cioè `fault_index=0` nel bridge.
La seguente esecuzione di `run_pipeline.py` usa quindi il fault `index=0`,
wire `N23`, stuck-at-0. Il cono ha 4 ingressi, un'uscita e 9 assegnamenti di
rilevamento:

```text
1000, 1100, 1010, 0001, 1001, 0101, 1101, 0011, 1011
```

Risultati della simulazione statevector:

| Algoritmo | Iterazione migliore | Probabilita' di successo | Assegnamento migliore | Tempo wall-clock |
|---|---:|---:|---|---:|
| Grover | 0 | 0.5625000000000001 | `1000` | 0.083176 s |
| SKW | 2 | 0.5625000000000223 | `1101` | 0.490158 s |

Questi risultati sono riproducibili con `--enumerate-solutions`; senza il flag
si usa il calendario a intervalli crescenti per $K$ ignoto e non si riporta la
probabilita' di successo esatta.

L'export del miter Rust ha richiesto **0.142683 s**. In questa singola
esecuzione Grover è risultato **5.89x piu' rapido** di SKW, con una differenza
di **0.406982 s**; le probabilita' di successo sono praticamente uguali.
Questi sono tempi osservati della simulazione CPU su questo computer, non tempi
di esecuzione su hardware quantistico. Variano in base all'ambiente e non
costituiscono, da soli, una misura dello speedup algoritmico teorico.

#### C432 (`N = 432`)

File:

```text
atpg\atpg_rust\benchmarks\converted_to_atlanta_iscas89\c432_to_iscas89_atlanta.bench
```

Il circuito intero ha 36 ingressi. La lista corrente contiene 472 fault:
`fault_index=0` produce un cono di 36 ingressi. L'enumerazione esatta è rifiutata dal limite di 20. Una verifica degli indici 0--471 ha trovato 468 fault con coni da 36 ingressi e 2 coni da 27; gli indici 401 e 402 non hanno completato l'esportazione entro 30 secondi. Senza `--enumerate-solutions`, il miter può comunque essere esportato, ma la statevector per 36 ingressi è probabilmente impraticabile.

Il comando per ripetere la verifica di un fault scelto è:

```powershell
$FAULT_INDEX = 0
cargo run -- miter_json "benchmarks\converted_to_atlanta_iscas89\c432_to_iscas89_atlanta.bench" $FAULT_INDEX --enumerate-solutions
```

Sostituisci `0` con l'indice zero-based del fault che vuoi verificare.

#### C880 (`N = 880`)

File:

```text
atpg\atpg_rust\benchmarks\converted_to_atlanta_iscas89\c880_to_iscas89_atlanta.bench
```

Un esempio gia' esportato è `fault_index=948` (numero 949 nella lista corrente di 949 fault): fault di ramo `N17->N270`, stuck-at-1. Il cono ha 7 ingressi, 8 gate sul lato corretto, 8 sul lato guasto e 8 assegnamenti di rilevamento (calcolati con `--enumerate-solutions`). Per provarlo nel prompt precedente, inserisci `N=880` e `fault_number=949`.

Questo esempio illustra anche un limite pratico: pur avendo solo 7 ingressi, il miter richiede 18 ancilla. SKW aggiunge inoltre il registro della moneta; la statevector puo' quindi richiedere diversi GB di memoria. Se l'esecuzione termina per memoria o impiega troppo, scegli un fault con un cono/grafo più piccolo.

### 6. Limiti e interpretazione dei risultati

- L'esportatore enumera i pattern del cono nel simulatore PPSFP Rust solo con `--enumerate-solutions`; questa modalita' rifiuta coni oltre 20 ingressi. Il limite non garantisce che una statevector con quelle dimensioni sia praticabile.
- Il numero di ingressi è quello **dopo** la riduzione del cono, non il totale della netlist.
- Senza enumerazione, la ricerca presuppone che esista almeno un assegnamento di rilevamento. Se $K=0$, il calendario continua a ripetere i tentativi e non termina; non determina classicamente che il fault sia non rilevabile.
- La probabilita' di successo esatta è disponibile solo con enumerazione. Nessuna di queste probabilita' è una misura su hardware quantistico.

## Parte II - Grover: dal predicato ATPG alle funzioni Python

Questa parte segue l'implementazione effettivamente chiamata da [`run_pipeline.py`](./run_pipeline.py): Grover cerca gli ingressi che rilevano il fault nel miter reversibile.

### 2.1 Spazio di ricerca e predicato

$p$ è il numero di ingressi primari del circuito completo. Rust riduce il problema al cono del fault: siano $L\le p$ gli ingressi rimasti nel cono. Gli ingressi esclusi non cambiano la rilevazione; Python cerca quindi su $L$ bit, con $N=2^L$ vertici. Nello spazio completo ogni soluzione del cono ha $2^{p-L}$ completamenti, quindi $K_{\mathrm{full}}=2^{p-L}K_{\mathrm{cone}}$ e il rapporto $N/K$ resta invariato.

Una codifica CNF di Tseitin aggiunge variabili interne $z$; qui indichiamo con $r$ il loro numero, per non confonderlo con $q$, il numero di uscite. Cercare direttamente su $(x,z)$ allargherebbe il registro a $2^{p+r}$ stati; dato che a ogni $x$ corrisponde uno $z$ coerente, il numero di soluzioni resta $K$ e il costo ideale cresce da $\sqrt{2^p/K}$ a $2^{r/2}\sqrt{2^p/K}$. La pipeline evita questo fattore: i fili interni sono ancilla calcolate reversibilmente dal miter, non variabili di ricerca. Il registro di posizione contiene soltanto i $L$ ingressi del cono.

Per ciascuna uscita $j$, il miter confronta il circuito corretto $C$ con quello guasto $C_f$:

$$
g_f(x)=\bigvee_{j=1}^{q}\big(C_j(x)\oplus C_{f,j}(x)\big).
$$

Se almeno un'uscita differisce, $g_f(x)=1$ e il pattern rileva il fault.
L'insieme $\mathcal S=\{x:g_f(x)=1\}$ ha cardinalità $K$.

In `run_grover_miter`, `n_vars` è $L$ e `n_states` è $N$. Se si abilita`--enumerate-solutions`, `solution_assignments` contiene $\mathcal S$,
esportato da Rust e validato da `validate_miter_solutions`; serve a conoscere
$K$ e a calcolare le probabilita' esatte. Per default vale `None`: il runner applica il calendario di Boyer a intervalli crescenti, campiona un input e lo verifica classicamente, ripetendo la ricerca se non rileva il fault. In entrambe le modalita' l'oracolo quantistico calcola reversibilmente $g_f$; la lista classica non ne fa parte.

### Mappa rapida: formule e implementazione

La tabella collega le formule alla parte Python effettivamente eseguita dalla pipeline. Le formule teoriche non implicano che la lista delle soluzioni debba essere enumerata: il predicato viene calcolato dall'oracolo reversibile.

| Formula | Significato | Corrispondenza Python |
|---|---|---|
| $g_f(x)=\bigvee_j(C_j(x)\oplus C_{f,j}(x))$ | Un pattern rileva il fault se almeno un'uscita cambia. | [miter_oracle.py](./miter_oracle.py): `evaluate_miter_assignment` verifica un pattern classico; `append_miter_phase_oracle` calcola il predicato reversibilmente. |
| $O(\sqrt{N/K})$ | Complessita' ideale in chiamate all'oracolo, non tempo CPU; nel runner $N=2^L$ dopo la riduzione al cono. | [grover.py](./grover.py): ogni `_append_grover_miter_iteration` include il costo del miter. La simulazione statevector e il wall-clock hanno costi ulteriori. |
| Stato uniforme e oracolo di fase | Tutti i pattern partono con ampiezza uguale; il predicato applica fase $-1$ alle soluzioni. | [grover.py](./grover.py): `_initial_miter_circuit`, `_append_grover_miter_iteration`; [miter_oracle.py](./miter_oracle.py): `append_miter_phase_oracle`. |
| Oracolo CNF strutturale: $U_C^\dagger O_\land U_C$ | Compute delle clausole, marcatura della congiunzione, uncompute. | [grover.py](./grover.py): `_compute_clauses`, `_mark_all_clauses`, `_phase_oracle_cnf`. è il percorso DIMACS autonomo, non il miter usato da `run_pipeline.py`. |
| $D=2\ket{s}\bra{s}-I$ e $Q=DO_f$ | Diffusore e iterazione Grover. | [grover.py](./grover.py): `_diffuser` e `_append_grover_miter_iteration`; la circuiteria usa $-D$, cioè una fase globale irrilevante per le probabilita'. |
| $P_k=\sin^2((2k+1)\theta)$, $\sin^2\theta=K/N$ e $k_{\mathrm{opt}}=\lfloor\pi/(4\theta)\rfloor$ | Iterazioni ottimali quando $K$ è noto. | [grover.py](./grover.py): ramo di `run_grover_miter` con lista delle soluzioni; calcola $K$, simula fino a `optimal_iterations` e riporta le probabilita'. |
| Ricerca di Boyer per $K$ ignoto | Estrae $t$ in intervalli crescenti, misura e verifica il pattern, poi ripete se necessario. | [miter_oracle.py](./miter_oracle.py): `_search_unknown_k`, chiamata da Grover e SKW. Il fattore $6/5$ è la concretizzazione del calendario nel codice. |
| Moneta marcata e shift $S\ket{d,x}=\ket{d,x\oplus e_d}$, $U_F=SC_F$ | SKW applica la moneta di Grover fuori dalle soluzioni e $-I$ sulle soluzioni, poi sposta di un bit. | [qw_skw.py](./qw_skw.py): `_grover_coin`, `_applica_coin_marcata_skw_miter`, `_applica_shift`, `_circuit_at_miter_iteration`. |
| Evoluzione della ricerca SKW | Stima spettrale dei passi SKW; con $K$ ignoto, intervalli crescenti e verifica di posizione e vicini. | [qw_skw.py](./qw_skw.py): `run_skw_miter`; il ramo senza enumerazione verifica il pattern e i $L$ vicini, il ramo con enumerazione usa la scansione descritta nella sezione 3.4. |

**Due percorsi Python distinti:** `run_pipeline.py` chiama `run_grover_miter` e `run_skw_miter`, che usano il miter esportato da Rust e accettano `solution_assignments=None` per la modalita' a $K$ ignoto.
Le funzioni DIMACS `run_grover` e `run_skw` sono invece runner autonomi di confronto: chiamano `_soluzioni` e enumerano classicamente le assegnazioni per conoscere $K$. Non sono chiamate dalla pipeline ATPG e non sono controllate dal flag Rust `--enumerate-solutions`. La costruzione strutturale dell'oracolo CNF non enumera per sè la tabella di verita'; è il calcolo di $K$ dei runner DIMACS che enumera le soluzioni.

### 2.2 Stato uniforme

Lo stato uniforme è

$$
|s\rangle=H^{\otimes L}|0^L\rangle
       =\frac{1}{\sqrt N}\sum_{x\in\{0,1\}^L}|x\rangle.
$$

`_initial_miter_circuit` applica una Hadamard a ciascuno dei primi `n_vars` qubit. I qubit di lavoro del miter restano inizializzati a $|0\rangle$;  quindi, prima della ricerca, ogni pattern ha ampiezza $1/\sqrt N$ e probabilità $1/N$.

### 2.3 Oracolo di fase: miter reversibile, marcatura e pulizia

L'oracolo teorico è

$$
O_f|x\rangle=(-1)^{g_f(x)}|x\rangle
       =(I-2\Pi_f)|x\rangle,
\qquad
\Pi_f=\sum_{x\in\mathcal S}|x\rangle\langle x|.
$$

La sua realizzazione nel percorso ATPG è `append_miter_phase_oracle` in [`miter_oracle.py`](./miter_oracle.py), chiamata da `_append_grover_miter_iteration` in [`grover.py`](./grover.py). 
I passaggi corrispondono al calcolo reversibile del predicato e alla phase oracle:

1. **Calcolo dei due circuiti.** Si percorrono i gate di `good` e `faulty` nell'ordine topologico. Ogni uscita di gate viene calcolata in un'ancilla di lavoro nuova.
`_append_compute_gate` traduce le porte logiche in    operazioni reversibili: 
   - `BUF` in **CNOT**;
   - `NOT` in **X** e **CNOT**; 
   - `AND`, `NAND`,`OR` e `NOR` in **MCX** con eventuali **X** sui controlli o sul target; 
   - `XOR` e `XNOR` in **CNOT** e, per XNOR, un'**inversione del target**. 
   - Le costanti sono lasciate a zero (`CONST0`) o impostate con **X** (`CONST1`).
  
2. **XOR delle uscite.** Per ogni coppia di uscite corrispondenti, due CNOT calcolano nell'ancilla `difference` il valore $C_j(x)\oplus C_{f,j}(x)$.
3. **OR di rilevazione.** Un'ulteriore ancilla `detection_flag` riceve l'OR di tutti i bit `difference`. Essa contiene quindi proprio $g_f(x)$.
4. **Marcatura di fase.** Senza controlli di moneta, `qc.z(detection_flag)` moltiplica per $-1$ i rami con flag uguale a uno. Questo implementa $O_f|x\rangle=(-1)^{g_f(x)}|x\rangle$, senza misurare il flag.
5. **Uncompute.** Si annulla l'OR, si annullano gli XOR delle uscite e si applicano i gate dei due circuiti in ordine inverso. La fase resta sul registro degli ingressi, mentre tutte le ancilla tornano a $|0\rangle$.

Il numero di ancilla richiesto da `required_miter_ancillas` è
$$
|G|+|G_f|+q+1,
$$
cioè una per ogni gate dei due miter, una per ogni XOR d'uscita e una per il flag. È quindi il calcolo reversibile, non la ricerca, a dipendere dal numero di gate del miter.

L'oracolo CNF strutturale
$O_F^{\mathrm{str}}=U_C^\dagger O_\land U_C$. In `grover.py` è realizzato dal percorso separato per formule DIMACS:
`_compute_clauses` calcola ogni clausola in un'ancilla, `_mark_all_clauses` applica la marcatura controllata della congiunzione e `_phase_oracle_cnf` esegue compute–mark–uncompute. **`run_pipeline.py` non usa quel percorso**: marca invece il predicato ATPG tramite il miter appena descritto.

Nel percorso DIMACS i passaggi corrispondono più nel dettaglio a
$O_F^{\mathrm{str}}=U_C^\dagger O_\land U_C$:

1. `_clause_false_pattern` ricava dalla sintassi della clausola l'unica
   configurazione che la rende falsa: un letterale positivo $x_i$ è falso
   per $x_i=0$, uno negativo $\neg x_i$ per $x_i=1$.
2. `_compute_clauses` applica X ai controlli che devono valere zero e una
   MCX sulla rispettiva ancilla. Poiché `_initial_circuit` prepara le ancilla
   a $|1^m\rangle$, il target diventa
   $1\oplus\neg C_j(x)=C_j(x)$. Le X sui controlli vengono poi annullate.
3. `_mark_all_clauses` applica una Z se c'è una sola clausola; con più
   clausole usa H–MCX–H per applicare una fase negativa solo quando tutte le
   ancilla valgono uno, cioè quando $F(x)=\bigwedge_j C_j(x)=1$.
4. `_phase_oracle_cnf` ripete `_compute_clauses` per annullare i risultati
   intermedi. Le porte usate sono auto-inverse, quindi questa seconda
   applicazione è $U_C^\dagger=U_C$. Rimane la fase
   $(-1)^{F(x)}$, mentre le ancilla tornano a $|1^m\rangle$.

### 2.4 Diffusore e iterazione

Il diffusore matematico è

$$
D=2|s\rangle\langle s|-I.
$$

`_diffuser` lo sintetizza con Hadamard e X su ogni qubit di ricerca, una MCZ (H–MCX–H sull'ultimo qubit) e le porte X e Hadamard inverse. Con questa decomposizione il circuito realizza $I-2|s\rangle\langle s|=-D$, cioè il diffusore a meno di una fase globale $-1$. Una fase globale non cambia le probabilità misurate.

`_append_grover_miter_iteration` applica prima l'oracolo e poi il diffusore:

$$
Q=DO_f.
$$

Questa è l'iterazione matematica; il circuito Python usa $Q_{\mathrm{impl}}=(-D)O_f=-Q$. Il fattore $-1$ è una fase globale per iterazione, quindi anche dopo $k$ iterazioni cambia lo statevector solo per $(-1)^k$, senza cambiare alcuna probabilità. La sequenza realizza dunque le stesse due riflessioni: l'oracolo cambia il segno delle ampiezze marcate; il diffusore le riflette rispetto alla media e le amplifica.
Ponendo
$$
\sin\theta=\sqrt{K/N},
$$
la probabilità ideale dopo $k$ iterazioni è
$$
P_k=\sin^2((2k+1)\theta),
\qquad
k_{\mathrm{opt}}=\left\lfloor\frac{\pi}{4\theta}\right\rfloor.
$$
`run_grover_miter` calcola proprio `theta` e questo limite di iterazioni, poi simula gli stati per $k=0,\ldots,k_{\mathrm{opt}}$ e conserva il valore di `best_iteration` con probabilità osservata più alta. Se $K=0$ o $K=N$,
imposta zero iterazioni: non c'è una ricerca da amplificare.

### 2.5 Probabilità e assegnamento restituiti

`_success_probability` somma le probabilità dei basis state il cui registro degli ingressi corrisponde a un elemento di $\mathcal S$. Le ancilla sono riportate a zero dall'uncompute; il calcolo della probabilità marginale sulla posizione rende esplicito il raggruppamento dei basis state per assegnamento. Il codice maschera i $L$ bit meno significativi dello statevector, che Qiskit usa qui per i qubit di ingresso; la stringa restituita segue l'ordine degli ingressi in `good.inputs`. Successivamente `run_grover_miter` calcola la probabilità di ciascuna soluzione e riporta quella più probabile come `best_assignment`.

La complessità ideale è $O(\sqrt{2^p/K_{\mathrm{full}}})$ chiamate all'oracolo. Dopo la riduzione al cono il codice opera in $O(\sqrt{2^L/K_{\mathrm{cone}}})$; i due rapporti coincidono quando gli ingressi esclusi sono don't care. È complessità di query, non tempo wall-clock: il runner ricostruisce e simula circuiti e ogni query contiene il calcolo e l'uncompute del miter.

## Parte III - Quantum walk SKW: la dinamica sull'ipercubo in Python

Il modello teorico è lo SKW, implementato qui nel percorso della pipeline ATPG con oracolo reversibile del miter, non una formula CNF generica.

### 3.1 Posizione, moneta e stato iniziale

La posizione è un pattern $x\in\{0,1\}^L$, cioè un vertice dell'ipercubo con $N=2^L$. Il registro moneta sceglie una delle $L$ direzioni $d$, ciascuna corrispondente all'inversione di un ingresso.
Servono $c=\lceil\log_2 L\rceil$ qubit per codificare le  direzioni.
Quando $L$ non è una potenza di due, i codici da $L$ a $2^c-1$ sono stati di moneta inutilizzati.

`_grover_coin(L)` costruisce il vettore
$$
|s_C\rangle=\frac{1}{\sqrt L}\sum_{d=0}^{L-1}|d\rangle
$$
e la riflessione
$$
G_C=2|s_C\rangle\langle s_C|-I_C.
$$
Il codice usa indici di direzione da 0 a $L-1$. Le componenti di moneta
non valide sono inizializzate a zero. `_grover_coin` restituisce anche la matrice di $G_C$, ma il runner miter usa il vettore $|s_C\rangle$ per sintetizzare l'operatore con la
coniugazione descritta nella sezione 3.2.

`_prepara_stato_miter` applica Hadamard alle posizioni e `prepare_state` alla moneta, ottenendo
$$
|\psi_0\rangle=|s\rangle|s_C\rangle,
\qquad
|s\rangle=\frac{1}{\sqrt N}\sum_x|x\rangle.
$$
Le ancilla del miter sono aggiunte in $|0\rangle$. 

L'ordine fisico dei qubit in Qiskit è prima posizione e poi moneta; ciò cambia solo la codifica degli indici, non il prodotto matematico dei registri.

### 3.2 Moneta marcata SKW

La moneta controllata dalla soluzione è definita da:

$$
C_F=G_C\otimes(I-\Pi_F)-I_C\otimes\Pi_F,
\qquad U_F=SC_F.
$$

Quindi, per una posizione non soluzione, la moneta agisce come $G_C$; per una posizione marcata, agisce come $-I_C$. La funzione `_applica_coin_marcata_skw_miter` realizza questa scelta con la seguente sequenza:

1. `StatePreparation(coin_state).inverse()` applica $A_C^\dagger$, che porta $|s_C\rangle$ a $|0^c\rangle$.
2. `append_miter_phase_oracle(..., coin_zero_controls=coin_qubits)` applica la fase del predicato ATPG **solo** se il pattern rileva il fault e tutti i qubit di moneta sono zero. Le X temporanee sui qubit di moneta    trasformano il controllo su $|0^c\rangle$ in un controllo MCX su
   $|1^c\rangle$; l'H–MCX–H sul flag realizza la fase controllata.
3. `DiagonalGate` applica $R_0=2|0^c\rangle\langle0^c|-I_C$: fase $+1$ sul codice zero e $-1$ sugli altri codici.
4. `StatePreparation(coin_state)` applica $A_C$ e riporta il registro alla base originale.

La sequenza dimostra l'equivalenza con la moneta SKW. Se $x$ non è marcato, il passo 2 non introduce fase e
$$
A_C R_0 A_C^\dagger
=2|s_C\rangle\langle s_C|-I_C
=G_C.
$$
Se $x$ è marcato, il passo 2 aggiunge $-1$ sul codice zero, mentre
$R_0$ vale $+1$ proprio su quel codice e $-1$ su tutti gli altri:
il prodotto è $-I_C$. La coniugazione per $A_C$ non cambia
quest'identità. Così il codice realizza $G_C$ sui vertici non marcati e
$-I_C$ sui vertici marcati, come nell'equazione mostrata sopra.

Il flag e le ancilla usati per calcolare il fault vengono poi uncomputed
all'interno di `append_miter_phase_oracle`: l'informazione del fault resta
nella fase del ramo, non nei registri di lavoro.

### 3.3 Shift sull'ipercubo

Lo shift matematico è

$$
S|d,x\rangle=|d,x\oplus e_d\rangle,
\qquad
S=\sum_{d=0}^{L-1}|d\rangle\langle d|\otimes X_d.
$$

`_applica_shift` scorre ogni direzione valida $d$, controlla che il registro moneta contenga il codice binario di $d$ e applica una MCX al qubit di posizione $d$. I controlli a zero vengono realizzati con X temporanee prima e dopo la MCX. Per quel codice moneta viene quindi invertito esattamente il bit $x_d$, ossia $x\mapsto x\oplus e_d$.
Il codice non modifica le posizioni quando la moneta contiene un codice inutilizzato $d\ge L$; tali codici restano non popolati partendo da $|s_C\rangle$.

### 3.4 Passo di walk, iterazioni e probabilità

`run_skw_miter` costruisce lo stato iniziale e ripete, nell'ordine, `_applica_coin_marcata_skw_miter` e `_applica_shift`. L'ordine corrisponde esattamente a
$$
|\psi_t\rangle=U_F^t|\psi_0\rangle,
\qquad U_F=SC_F,
$$
poiché gli operatori agiscono da destra verso sinistra: prima la moneta marcata $C_F$, poi lo shift $S$.

La probabilità di una posizione $x$ è la somma delle probabilità su tutte le direzioni della moneta e su tutte le ancilla. `_probabilita_soluzioni` estrae questa marginale usando i $L$ bit meno significativi dello state vector e somma i termini per cui il pattern appartiene a $\mathcal S$.
Con l'enumerazione attiva, `run_skw_miter` valuta la probabilità totale di successo per ogni iterazione e restituisce la soluzione individuale con probabilità maggiore. Senza enumerazione, sceglie $t$ con il calendario di Boyer a intervalli crescenti, misura una posizione e verifica classicamente quella posizione e i suoi $L$ vicini a distanza 1. Se nessuno rileva il fault, ripete con un nuovo $t$; non restituisce una probabilità esatta.

Per soluzioni isolate si usa la stima spettrale
$$
\Lambda_L\simeq2,\qquad
t^\star=\frac{\pi}{4}\sqrt{\frac{N\Lambda_L}{K}}
       \simeq\frac{\pi}{4}\sqrt{\frac{2N}{K}},\qquad
p^\star\simeq\frac{1}{\Lambda_L}\simeq\frac12.
$$
L'equazione secolare `eq:secolare_ipercubo` non viene risolta e il codice non calcola $\Lambda_L$. I due rami di  `run_skw_miter` usano invece metodi diversi:

**Con `--enumerate-solutions`**, $K$ è noto dalla lista Rust. Per $0<K<N$ il runner usa la scala
$$
t_{\mathrm{scale}}=\frac{\pi}{2}\sqrt{\frac{N}{2K}},
\qquad
t_{\max}=\left\lceil1.5\,t_{\mathrm{scale}}\right\rceil.
$$
Questa finestra è una scelta implementativa:
il runner simula ogni intero $t$ da zero a `t_max`, calcola la probabilita' totale sugli elementi della lista e riporta il massimo osservato come `best_iteration`. Per soluzioni isolate usa l'approssimazione $\Lambda_L\simeq2$; non modella la geometria particolare. Per un test cube di dimensione $c$ si usa $\Lambda_c\simeq2L/(L-c)$, che puo' cambiare sia i passi sia la probabilita' rispetto al modello di soluzioni isolate. Il codice non calcola $c$ nè $\Lambda_c$; la geometria dei test cube è oggetto del Blocco 2. Se $K=0$ o $K=N$, il runner evita la formula e imposta zero iterazioni.

**Senza enumerazione**, $K$ e la probabilita' esatta non sono disponibili: `_search_unknown_k` sceglie $t$ con intervalli crescenti fino a $\lceil(\pi/2)\sqrt{N/2}\rceil$, la stima per $K=1$. A ogni tentativo `run_skw_miter` misura una posizione $x$, verifica $g_f(x)$ e, se non è soluzione, prova $g_f(x\oplus e_d)$ per tutte le $L$ direzioni. Se nessuna verifica rileva il fault, sceglie un nuovo $t$. Il limite deriva dalla stima isolata; non è una stima di $K$ e non risolve l'equazione
secolare. Questa modalita' presuppone $K>0$.

Nel risultato senza enumerazione, `sampled_assignment` è la posizione misurata; `best_assignment` e `detected_assignment` sono il pattern che ha superato la verifica classica.
Per SKW, `sample_detected` indica se il pattern misurato stesso rileva il fault; `neighbor_detected` indica se è stato trovato in uno dei vicini. `iteration_interval` riporta $[0,m-1]$ per il tentativo riuscito e `search_attempts` conta anche il tentativo riuscito.

Infine, `validate_skw` e `_skw_reference` in [`qw_skw.py`](./qw_skw.py) forniscono un confronto indipendente della dinamica SKW su istanze piccole: la prima funzione confronta lo statevector Qiskit con un'evoluzione esplicita di moneta marcata e shift, la seconda implementa direttamente queste due trasformazioni. È una verifica del circuito quantistico, distinta dalla simulazione Rust che fornisce i pattern di rilevamento ATPG.
