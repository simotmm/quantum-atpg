# ATPG quantistico: panoramica dei quattro blocchi

Questa cartella raccoglie quattro blocchi di lavoro che studiano l'applicazione di Grover e dei quantum walk coined al test automatico dei circuiti (ATPG). Il flusso parte da circuiti ISCAS in formato `.bench`, analizza fault stuck-at e usa il **miter** tra circuito corretto e circuito guasto per individuare gli assegnamenti d'ingresso che rilevano ciascun fault.

## I quattro blocchi

### Blocco 1 — Pipeline ATPG e ricerca quantistica

Legge il benchmark e la lista dei fault tramite il progetto Rust condiviso, seleziona un fault e riduce il circuito al cono osservabile. Esporta il miter reversibile e lo usa come oracolo per eseguire un runner Grover e un runner SKW. Gli assegnamenti misurati vengono verificati classicamente; la modalità esatta usa counting/amplitude amplification per Grover e segnala esplicitamente quando l'esattezza SKW non è dimostrabile.

Per dettagli e comandi: [README del Blocco 1](./blocco_1/README.md).

### Blocco 2 — Geometria dei test cube

Ottiene l'insieme degli assegnamenti che rilevano ciascun fault tramite ricerca iterativa e completamento esaustivo con l'oracolo, quindi li raggruppa in test cube massimali. Analizza dimensioni, adiacenze e geometria delle soluzioni sull'ipercubo, quindi confronta la previsione dell'equazione secolare con la simulazione numerica del walk SKW. Il completamento può richiedere fino a \(2^L\) interrogazioni e non costituisce una ricerca quantistica con speedup.

Per dettagli e comandi: [README del Blocco 2](./blocco_2/README.md).

### Blocco 3 — Varianti di quantum walk

Confronta tre varianti del walk SKW sui miter ATPG: lackadaisical (con loop), con moneta statica pesata tramite SCOAP e con moneta dipendente dalla posizione, guidata dai mismatch del miter. Le confronta con SKW e Grover e include WalkSAT come baseline classica. La moneta guidata è una simulazione euristica che precomputa segnali sull'intero spazio; non è una costruzione scalabile di un oracolo quantistico.

Per dettagli e comandi: [README del Blocco 3](./blocco_3/README.md).

### Blocco 4 — Stima delle risorse

Stima le risorse per iterazione di Grover, SKW e delle tre varianti del Blocco 3: qubit, porte, T-count e profondità. Quando possibile compila i circuiti con Qiskit; oltre la soglia configurata usa una stima logica analitica. Confronta inoltre le probabilità a parità di budget T e valuta gli esiti definiti nel piano di lavoro.

Per dettagli e comandi: [README del Blocco 4](./blocco_4/README.md).

## Come si collegano

```text
Circuito ISCAS (.bench)
        |
        v
Rust: parsing, lista fault, fault injection e miter sul cono
        |
        +--> Blocco 1: oracolo reversibile, Grover e SKW
        |
        +--> Blocco 2: soluzioni, test cube e geometria
        |
        +--> Blocco 3: varianti di walk e baseline WalkSAT
        |
        +--> Blocco 4: circuiti, stima risorse e confronto a budget T uguale
```

Il miter e il bridge Python verso Rust sono condivisi; i blocchi successivi riutilizzano inoltre, dove indicato nei rispettivi README, le analisi dei test cube e la dinamica SKW. I report generati sono salvati nelle cartelle `risultati/` dei singoli blocchi.

## Avvio rapido

Ogni blocco ha il proprio `requirements.txt` e le istruzioni complete nel relativo README. In generale, occorrono Python e Rust/Cargo; il progetto Rust condiviso è nella cartella sorella `atpg/atpg_rust`. Dalla cartella di un blocco, creare l'ambiente e installare le dipendenze con:

```powershell
py -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

I runner sono `run_pipeline.py`, `run_pipeline2.py`, `run_pipeline3.py` e `run_pipeline4.py` nelle rispettive cartelle. I Blocchi 2, 3 e 4 usano C17 e tutti i fault come configurazione predefinita; per il Blocco 1, consultare le opzioni e il comportamento interattivo descritti nel suo README.

## Nota sull'interpretazione

Le simulazioni dei walk e di Grover sono simulazioni numeriche/classiche di ampiezze, non esecuzioni su hardware quantistico. Il completamento esaustivo necessario per calcolare l'intero insieme di soluzioni nei Blocchi 2–4 non è una procedura di ricerca quantistica e può costare \(O(2^L)\). Le stime e le compilazioni del Blocco 4 descrivono il modello documentato nel relativo README e non includono rumore, routing hardware o correzione d'errore.
