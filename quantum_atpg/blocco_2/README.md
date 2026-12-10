# Blocco 2: geometria dei test cube ATPG

Questa cartella implementa il **Blocco 2** del piano di lavoro. Parte dalla pipeline ATPG del Blocco 1 e caratterizza la
geometria degli assegnamenti che rilevano ciascun fault: cubi di test, adiacenze sull'ipercubo e confronto fra previsione secolare e dinamica del quantum walk SKW.

Il flusso è:

```text
netlist ISCAS (.bench)
    -> fault selezionato (o tutti i fault)
    -> miter da Rust ridotto al cono
    -> enumerazione classica degli assegnamenti di rilevamento
    -> cubi di test massimali e grafo di adiacenza
    -> equazione secolare di rango K
    -> simulazione numerica SKW sull'insieme reale delle soluzioni
    -> report JSON per fault
```

Per parsing della risposta e modello del miter, il runner riutilizza
[`atpg_rust_bridge.py`](../blocco_1/atpg_rust_bridge.py) e [`miter_oracle.py`](../blocco_1/miter_oracle.py) del Blocco 1, senza duplicarli in questa cartella. La parte SKW del Blocco 2 non costruisce un circuito Qiskit con le ancilla del miter: simula direttamente il registro posizione-moneta, applicando l'insieme classico dei pattern rilevanti come predicato di marcatura direttamente nella simulazione.

## 1. Notazione e ambito

Per un fault $f$, il miter confronta il circuito corretto $C$ con il circuito
guasto $C_f$. Il predicato di rilevazione è

$$
g_f(x)=\bigvee_{j=1}^{q}
       \left(C_j(x)\oplus C_{f,j}(x)\right).
$$

La pipeline Rust elimina gli ingressi primari fuori dal cono del fault. In
questa cartella:

- $L$ è il numero di ingressi primari del **cono ridotto**;
- $N=2^L$ è il numero di vertici dello spazio di ricerca;
- $S_f=\{x\in\{0,1\}^L:g_f(x)=1\}$ è l'insieme degli assegnamenti che rilevano
  il fault;
- $K=|S_f|$ è il numero di vertici marcati;
- $c$ è il numero di ingressi don't care di un test cube.

$L$ non va confuso con il numero di ingressi dell'intera netlist. Le stringhe
di assegnamento e i pattern dei cubi seguono l'ordine degli ingressi in
`miter.good.inputs`: il carattere in posizione zero corrisponde al primo
ingresso del cono, che è anche il bit meno significativo nella
rappresentazione intera usata dal bridge.

Il fault inserito nella CLI è numerato a partire da **1**; Rust riceve un
indice a partire da **0**. Senza argomento `fault`, il runner tenta di
analizzare tutti i fault del benchmark. Un fault che non raggiunge alcuna
uscita primaria viene riportato come non osservabile; gli altri errori
dell'esportazione non vengono ignorati.

## 2. Avvio e struttura

Apri PowerShell e spostati in `blocco_2`:

```powershell
cd C:\Users\Studio\Desktop\tesi\quantum_atpg\blocco_2
```

Prepara l'ambiente Python e verifica che Rust/Cargo sia disponibile:

```powershell
py -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
cd C:\Users\Studio\Desktop\tesi\atpg\atpg_rust
cargo test
```

Per eseguire la configurazione predefinita senza argomenti:

```powershell
cd C:\Users\Studio\Desktop\tesi\quantum_atpg\blocco_2
.\venv\Scripts\python.exe .\run_pipeline2.py
```

Il runner seleziona C17 (`17`) e analizza tutti i fault. Usa i limiti
predefiniti `--max-walk-inputs 12`, `--max-secular-solutions 64` e
`--max-steps 1000`; il limite sui passi è un massimo, mentre l'orizzonte
effettivo è normalmente determinato dalla previsione secolare. Il report viene
scritto in
`blocco_2\risultati\c17_to_iscas89_atlanta_all_blocco2.json`.

Il bridge esegue `cargo run` e usa l'esportatore miter Rust. Per analizzare il
fault 1 di C17:

```powershell
cd C:\Users\Studio\Desktop\tesi\quantum_atpg\blocco_2
.\venv\Scripts\python.exe .\run_pipeline2.py 17 1
```

Il primo argomento, se fornito, puo' essere il numero di un benchmark ISCAS
convertito o il percorso a un file `.bench`. Se viene omesso, viene usato C17.
Omettendo il fault il runner tenta l'analisi di tutti i fault:

```powershell
.\venv\Scripts\python.exe .\run_pipeline2.py 17
.\venv\Scripts\python.exe .\run_pipeline2.py C:\dati\circuito.bench 4
```

I principali file sono:

| File | Ruolo |
|---|---|
| [`run_pipeline2.py`](./run_pipeline2.py) | CLI, orchestration per fault e scrittura del report |
| [`atpg_rust_bridge.py`](../blocco_1/atpg_rust_bridge.py) | chiamata a Rust, decodifica JSON e validazione del miter (riusato) |
| [`miter_oracle.py`](../blocco_1/miter_oracle.py) | modello Booleano del miter e valutazione del predicato (riusato) |
| [`test_cube_analysis.py`](./test_cube_analysis.py) | enumerazione dei cubi massimali e statistiche di adiacenza |
| [`skw_analysis.py`](./skw_analysis.py) | spettro libero, equazione secolare e simulazione SKW |
| [`tests/test_block2.py`](./tests/test_block2.py) | test unitari per cubi, walk e radici secolari |

`run_pipeline2.py` aggiunge la cartella `blocco_1` al percorso di importazione e usa i moduli condivisi citati sopra. Non è necessario duplicare qui `grover.py` o il runner del Blocco 1, perchè questo blocco studia la geometria dei test cube e la dinamica SKW, non confronta le esecuzioni circuitali di Grover e SKW.

## 3. Passi della pipeline

Il punto di ingresso è
[`run_pipeline`](./run_pipeline2.py), avviato da `main`.

1. **Risoluzione del benchmark.** `get_benchmark` accetta un percorso `.bench` oppure il numero di un benchmark presente nella cartella Rust `benchmarks/converted_to_atlanta_iscas89`.
2. **Esportazione del fault miter.** `_load_fault` chiama
   `load_miter_from_atpg_rust` con `enumerate_solutions=False`. Rust costruisce la lista dei fault, seleziona il fault richiesto, applica il fault injection, trova il cono che raggiunge le uscite osservabili e restituisce solo i circuiti `good` e `faulty` e gli ingressi del cono.
3. **Enumerazione completa dei pattern.** `enumerate_miter_solutions_quantum` ripete Grover escludendo i test già trovati. Quando Boyer esaurisce il budget, il completamento visita deterministicamente ogni assegnamento residuo, prepara lo stato di base corrispondente e interroga il circuito-oracolo reversibile. Questo dà completezza anche per l'insieme vuoto, ma è una scansione esaustiva, non un algoritmo di ricerca quantistica con speedup; può richiedere fino a $2^L$ interrogazioni, oltre ai round Grover. Non viene invocata l'enumerazione Rust.
4. **Estrazione dei cubi.** `enumerate_test_cubes` parte dagli assegnamenti rilevanti e combina iterativamente due cubi fratelli, identici tranne per un bit fissato, sostituendo quel bit con `-`. Alla fine conserva i cubi non ulteriormente generalizzabili: i **cubi massimali** (prime implicants) contenuti interamente in $S_f$.
5. **Geometria.** `analyze_solution_geometry` costruisce il grafo indotto da $S_f$ sull'ipercubo e ricava gradi, archi, componenti connesse e vertici isolati. Calcola inoltre le sovrapposizioni e le adiacenze fra i cubi massimali.
6. **Previsione secolare.** `secular_prediction` costruisce i blocchi di Fourier del walk libero, risolve numericamente l'equazione secolare associata all'insieme reale dei $K$ vertici marcati e ne ricava la prima fase positiva rilevante.
7. **Simulazione SKW.** `simulate_skw` propaga le ampiezze nel tempo e misura a ogni iterazione la probabilita' totale di trovarsi in $S_f$. L'orizzonte comprende fino a due volte il numero di iterazioni previsto, con un minimo di 10 passi, ed è limitato da `--max-steps`.
8. **Report.** Per ogni fault vengono salvati esito di rilevabilità (`detectable`/`undetectable`), input, soluzioni, cubi, statistiche geometriche, radici secolari e risultati della simulazione in un JSON.

## 4. Test cube: definizione e corrispondenza col codice

Un pattern parziale $q\in\{0,1,-\}^L$ definisce il cubo

$$
Q(q)=\{x\in\{0,1\}^L:
       x_i=q_i\ \text{per ogni posizione }i\text{ con }q_i\ne-\}.
$$

Il simbolo `-` indica un ingresso don't care: in quella posizione il valore
può essere 0 oppure 1 e non è fissato dal pattern.

Il pattern è un test cube per il fault $f$ se ogni sua estensione rileva il
fault:

$$
Q(q)\subseteq S_f.
$$

Se $c$ posizioni sono `-`, il cubo ha dimensione $c$ e contiene $2^c$
assegnamenti:

$$
c(q)=|\{i:q_i=-\}|,\qquad |Q(q)|=2^{c(q)}.
$$

Il codice rappresenta un cubo con una coppia intera `(value, fixed_mask)`.
Un bit a 1 in `fixed_mask` è fissato; uno a 0 è don't care. Il cubo contiene $x$ quando

$$
(x\mathbin{\&}\texttt{fixed\_mask})=\texttt{value}.
$$

L'algoritmo iterativo in `enumerate_test_cubes` è una forma di
Quine--McCluskey: due pattern con la stessa maschera si combinano quando differiscono in esattamente un bit fissato. I cubi ottenuti vengono deduplicati a ogni livello. Un cubo che non è stato combinato nell'ultimo livello raggiungibile è massimale. Il runner verifica inoltre che l'unione dei cubi massimali copra tutti gli assegnamenti in $S_f$.

I cubi massimali **possono sovrapporsi**. Per questo la somma delle loro cardinalita' non è necessariamente $K$ e non deve essere interpretata come un conteggio di soluzioni senza duplicati. `solution_count` riporta $K$, mentre ogni elemento di `test_cubes` descrive un cubo, con pattern, dimensione, cardinalita' e nomi degli ingressi don't care.

## 5. Geometria e adiacenza reciproca

Le soluzioni sono vertici dell'ipercubo booleano $Q_L$. Due vertici sono
adiacenti se differiscono in un solo bit. Il grafo indotto dalle soluzioni è

$$
G_f=(S_f,E_f),\qquad
E_f=\{\{x,y\}:x,y\in S_f,\ d_H(x,y)=1\},
$$

dove $d_H$ è la distanza di Hamming. L'arco è non orientato, quindi
l'adiacenza è reciproca. Per ogni soluzione $x$, il grado è

$$
\deg_f(x)=|\{i\in\{0,\ldots,L-1\}:x\oplus 2^i\in S_f\}|.
$$

`geometry.solution_graph` riporta:

- numero di vertici $K$ e archi non orientati;
- numero di componenti connesse e di vertici isolati;
- grado medio e distribuzione dei gradi.

Per una coppia di cubi, il codice registra:

- una **sovrapposizione** se condividono almeno un assegnamento di $S_f$;
- un'**adiacenza** se esiste un arco $\{x,y\}\in E_f$ con $x$ coperto dal
  primo cubo e $y$ dal secondo, o viceversa.

Le adiacenze fra cubi sono quindi ricavate dal grafo delle soluzioni, non
dalla sola distanza fra le stringhe dei pattern. `dimension_distribution`
conta i cubi massimali per valore di $c$; non è una partizione delle
soluzioni.

## 6. Walk SKW: operatori e simulazione

Il registro posizione ha $N=2^L$ vertici $x\in\{0,1\}^L$; il registro moneta
ha $L$ direzioni $d\in\{0,\ldots,L-1\}$. Lo stato uniforme della moneta è

$$
|s_C\rangle=\frac{1}{\sqrt L}\sum_{d=0}^{L-1}|d\rangle,
$$

e la moneta di Grover è

$$
G_C=2|s_C\rangle\langle s_C|-I_C.
$$

Agendo sulle ampiezze direzionali $\alpha_{d,x}$ di un vertice, questa moneta
effettua un'inversione rispetto alla media locale:

$$
\alpha_{d,x}\longmapsto 2\bar\alpha_x-\alpha_{d,x},\qquad
\bar\alpha_x=\frac1L\sum_d\alpha_{d,x}.
$$

Lo shift flip-flop sposta il vertice nella direzione indicata dalla moneta:

$$
S|d,x\rangle=|d,x\oplus e_d\rangle,\qquad S^2=I.
$$

Sia

$$
\Pi_f=\sum_{x\in S_f}|x\rangle\langle x|
$$

il proiettore sulle posizioni soluzione. La moneta marcata SKW applica $G_C$
alle posizioni non marcate e $-I_C$ a quelle marcate:

$$
C_f=G_C\otimes(I_P-\Pi_f)-I_C\otimes\Pi_f,\qquad
U_f=S\,C_f.
$$

Definendo $|\mu_x\rangle=|s_C\rangle|x\rangle$ e il walk libero
$U_0=S(G_C\otimes I_P)$, la stessa evoluzione si scrive

$$
U_f=U_0\left(I-2\sum_{x\in S_f}|\mu_x\rangle\langle\mu_x|\right).
$$

La fase cambia solo sulla componente di moneta uniforme delle posizioni
marcate; questa è la marcatura SKW, non una fase applicata indiscriminatamente
a tutte le componenti di moneta.

`simulate_skw` memorizza le ampiezze come array $\psi[x,d]$, inizializzato
uniformemente:

$$
\psi_0[x,d]=\frac{1}{\sqrt{NL}}.
$$

Ogni iterazione esegue i due passaggi seguenti:

1. **Moneta marcata.** Se $x\notin S_f$, applica l'inversione locale rispetto
   alla media. Se $x\in S_f$, cambia segno a tutte le direzioni:

   $$
   \psi'[x,d]=
   \begin{cases}
   2\bar\psi_x-\psi[x,d],&x\notin S_f,\\
   -\psi[x,d],&x\in S_f.
   \end{cases}
   $$

2. **Shift.** Per ogni direzione $d$, sposta l'ampiezza da $x$ a
   $x\oplus e_d$:

   $$
   \psi_{\mathrm{nuova}}[x\oplus e_d,d]=\psi'[x,d].
   $$

La probabilita' di successo misurata alla iterazione $t$ è

$$
P_f(t)=\sum_{x\in S_f}\sum_{d=0}^{L-1}|\psi_t[x,d]|^2.
$$

Il codice valuta $P_f(t)$ per $t=0,\ldots,T$ e riporta il massimo osservato
nella finestra, non il massimo globale se la finestra è stata troncata.
Questa è una simulazione numerica della dinamica posizione-moneta; non è
una misura su hardware quantistico e non costruisce le ancilla del circuito
reversibile del miter.

## 7. Equazione secolare e previsione

### 7.1 Caso di una riflessione di rango uno

Sia il walk libero diagonalizzato come

$$
U_0=\sum_j e^{i\varphi_j}|v_j\rangle\langle v_j|
$$

e sia $|\mu\rangle$ uno stato marcato normalizzato, con pesi spettrali
$w_j=|\langle v_j|\mu\rangle|^2$. Per
$U=U_0(I-2|\mu\rangle\langle\mu|)$, la condizione secolare è

$$
\sum_j w_j\cot\left(\frac{\omega-\varphi_j}{2}\right)=0,
\qquad e^{i\omega}\notin\operatorname{spec}(U_0).
$$

Quando la fase di ricerca è piccola, il testo usa l'approssimazione

$$
\omega\simeq2\sqrt{\frac{w_0}{\Lambda}},\qquad
\Lambda=\sum_{\varphi_j\ne0}
       \frac{w_j}{\sin^2(\varphi_j/2)}.
$$

Per $w_0=K/N$, il tempo e la probabilita' di successo al primo ordine sono

$$
t^\star\simeq\frac{\pi}{2\omega}
       \simeq\frac{\pi}{4}\sqrt{\frac{N\Lambda}{K}},
\qquad
p^\star\simeq\frac1\Lambda.
$$

Sono stime spettrali: in particolare $p^\star\simeq1/\Lambda$ non è una formula esatta per un insieme arbitrario di soluzioni.
Questa analisi segue le approssimazioni spettrali di `b.txt`: né il valore di $K$ da solo né la fase minima garantiscono probabilità unitaria. L'esattezza si verifica solo se la dinamica completa produce effettivamente tale probabilità; la pipeline riporta la curva simulata e non etichetta la previsione asintotica come garanzia.

### 7.2 Insieme reale di $K$ soluzioni

Con piu' posizioni marcate, la riflessione SKW agisce sul sottospazio generato da tutti gli stati $|\mu_x\rangle$, non su un solo vettore. Ponendo

$$
V=\big[|\mu_{x_1}\rangle\ \cdots\ |\mu_{x_K}\rangle\big],
\qquad
U_f=U_0(I-2VV^\dagger),
$$

la condizione secolare diventa matriciale. Se $P_j$ è il proiettore
sull'autospazio di $U_0$ con fase $\varphi_j$, si definisce

$$
M_{ab}(\omega)=
\sum_j\cot\left(\frac{\omega-\varphi_j}{2}\right)
       \langle\mu_{x_a}|P_j|\mu_{x_b}\rangle.
$$

Per una fase che non appartiene allo spettro libero, le radici rilevanti
soddisfano

$$
\det M(\omega)=0.
$$

Questa è l'estensione di rango $K$ usata nel codice per non sostituire
l'insieme reale delle soluzioni con una soluzione isolata o con un singolo
cubo. Per $K=1$ si riduce alla somma scalare precedente. La matrice è
costruita usando i blocchi di Fourier dell'ipercubo:

$$
|\chi_k\rangle=\frac1{\sqrt N}
       \sum_x(-1)^{k\cdot x}|x\rangle,\qquad
U_{0,k}=D_kG_C,\qquad
(D_k)_{dd}=(-1)^{k_d}.
$$

Gli autovettori dei blocchi forniscono le fasi $\varphi_j$ e gli elementi
$\langle\mu_{x_a}|P_j|\mu_{x_b}\rangle$. Il codice valuta gli autovalori della matrice hermitiana $M(\omega)$ negli intervalli delimitati dalle fasi del walk libero e cerca gli zeri con bisezione. `roots` nel JSON riporta le fasi trovate e la sovrapposizione del vettore di radice con la combinazione
uniforme delle soluzioni; il tempo viene stimato dalla prima fase positiva con sovrapposizione non nulla.

La conversione della fase in numero intero di iterazioni è:

$$
t_{\mathrm{pred}}=
\operatorname{round}\left(\frac{\pi}{2\omega_{\min}}\right).
$$

Per confrontare la stima di piccola fase con la dinamica simulata, il codice
riporta anche

$$
\Lambda_{\mathrm{eff}}=\frac{4K}{N\omega_{\min}^2},
\qquad
p_{\mathrm{pred}}\simeq\frac{1}{\Lambda_{\mathrm{eff}}}.
$$

Questa $\Lambda_{\mathrm{eff}}$ è ricavata dalla relazione al primo ordine
fra $\omega$, $K/N$ e $\Lambda$; per insiemi grandi o geometrie irregolari
puo' descrivere male il massimo effettivo. Il confronto con
$P_f(t_{\mathrm{pred}})$ e con il massimo numerico è proprio la verifica
richiesta dal Blocco 2, non una garanzia che la stima sia precisa.

### 7.3 Cubi come caso geometrico di riferimento

Se l'insieme marcato è un singolo sottocubo di dimensione $c$, allora
$K=2^c$. Come riferimento spettrale

$$
\Lambda_c=
\frac{K}{N}\sum_{w=1}^{L-c}
       \binom{L-c}{w}\frac{L}{w}
\simeq\frac{2L}{L-c},
\qquad c<L.
$$

Da questa approssimazione seguono

$$
t^\star\simeq\frac{\pi}{4}
       \sqrt{\frac{2L}{L-c}\frac{N}{K}},
\qquad
p^\star\simeq\frac1{\Lambda_c}.
$$

Il Blocco 2 non sostituisce pero' l'insieme reale con questa formula per un solo cubo: cubi diversi possono sovrapporsi e i loro vertici possono essere adiacenti. La matrice secolare di rango $K$ e la simulazione usano l'unione effettiva degli assegnamenti rilevanti.

## 8. Corrispondenza fra formule e codice

| Quantita' o passaggio | Implementazione |
|---|---|
| $g_f(x)$ e assegnamenti rilevanti $S_f$ | miter JSON Rust; decodifica in [`atpg_rust_bridge.py`](../blocco_1/atpg_rust_bridge.py) |
| $K=|S_f|$, $N=2^L$ | `analyze_fault` in [`run_pipeline2.py`](./run_pipeline2.py) |
| $Q(q)\subseteq S_f$ e $c=|\{i:q_i=-\}|$ | [`enumerate_test_cubes`](./test_cube_analysis.py) |
| $G_f=(S_f,E_f)$ e $d_H(x,y)=1$ | [`analyze_solution_geometry`](./test_cube_analysis.py) |
| $G_C=2|s_C\rangle\langle s_C|-I$ e $S|d,x\rangle=|d,x\oplus e_d\rangle$ | [`simulate_skw`](./skw_analysis.py) |
| $U_f=U_0(I-2VV^\dagger)$ e $\det M(\omega)=0$ | [`secular_prediction`](./skw_analysis.py) |
| $P_f(t)=\sum_{x\in S_f,d}|\psi_t[x,d]|^2$ | `simulate_skw` e `analyze_skw` in [`skw_analysis.py`](./skw_analysis.py) |
| Elaborazione per fault e JSON finale | [`run_pipeline`](./run_pipeline2.py) e `main` |

## 9. CLI, limiti e interpretazione dei risultati

La CLI espone tre limiti numerici e il percorso di output:

```powershell
.\venv\Scripts\python.exe .\run_pipeline2.py 17 1 `
  --max-walk-inputs 12 `
  --max-secular-solutions 64 `
  --max-steps 1000 `
  --output .\risultati\c17_fault1.json
```

| Opzione | Default | Effetto |
|---|---:|---|
| `benchmark` | `17` (C17) | Numero del circuito o percorso `.bench`; se omesso usa C17 |
| `fault` | tutti | Fault da analizzare, numerato da 1; se omesso analizza tutti i fault |
| `--max-walk-inputs` | 12 | Sopra $L$ il runner conserva cubi e geometria, ma non esegue la simulazione SKW |
| `--max-secular-solutions` | 64 | Sopra $K$ non costruisce/diagonalizza la matrice secolare densa; la simulazione puo' comunque essere eseguita |
| `--max-steps` | 1000 | Limita i passi simulati; il massimo riportato è solo quello nella finestra effettivamente calcolata |
| `--output` | automatico | File JSON, per default in `blocco_2/risultati/` |

La scansione esaustiva dell'insieme dei test può richiedere fino a
$2^L$ interrogazioni. La simulazione SKW memorizza $L2^L$ ampiezze complesse; il default 12 è una
protezione pratica e puo' essere cambiato, tenendo conto della memoria.
L'equazione secolare è risolta con una matrice densa $K\times K$, da cui il
limite configurabile su $K$. Un limite raggiunto viene scritto nello stato
del report, non sostituito da una stima silenziosa.

Il JSON predefinito contiene `format_version`, benchmark, conteggio dei fault e un elemento per ogni fault:

- `fault`, `fault_number`, `status` e `miter_seconds`;
- `n_variables`, `n_positions`, `solution_count` e
  `solution_assignments`;
- `solution_source` e `quantum_enumeration`, che distinguono i round Grover
  dal numero di interrogazioni esaustive dell'oracolo; `quantum_enumeration_seconds`
  misura il tempo complessivo di questa procedura;
- `test_cubes`, con `pattern`, `dimension`, `size` e `dont_care_inputs`;
- `geometry.solution_graph` e `geometry.test_cubes`;
- `skw.secular_prediction`, con `roots`, fase, iterazioni e stima di
  probabilita';
- `skw.simulation`, con orizzonte, iterazione migliore nella finestra,
  probabilita' massima osservata e probabilita' al tempo previsto.

Al termine, il runner stampa a schermo un riepilogo con benchmark, conteggio dei fault riportati/analizzati/non osservabili, percorso del JSON e una riga per fault. La tabella mostra stato, $K$, numero di cubi, stato secolare, iterazione della probabilita' massima osservata e valore di $P_{\max}$; per i fault non analizzati mostra lo stato e lascia non applicabili le altre colonne.

Per $K=0$ non ci sono cubi e la probabilita' di successo simulata è zero.
Per $K=N$ tutte le posizioni sono marcate e il caso è restituito
direttamente. Se il fault non raggiunge uscite primarie, lo stato è
`not_observable_at_primary_outputs`.

Il JSON è un risultato di analisi classica della geometria e di simulazione
numerica della dinamica SKW; non è una misura hardware. La simulazione non
misura il costo in porte o ancilla del miter reversibile. Le varianti con
monete guidate sono implementate separatamente nel **Blocco 3**; la stima delle risorse resta nel **Blocco 4**.

## 10. Test

Dalla cartella `blocco_2`:

```powershell
.\venv\Scripts\python.exe -m unittest discover -s .\tests -v
```

I test verificano la copertura e la dimensione dei cubi, le adiacenze reciproche, i casi $K=0$ e $K=N$, la dinamica SKW e la corrispondenza fra radici secolari e spettro esplicito su ipercubi piccoli.
