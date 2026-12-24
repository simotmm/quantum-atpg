
from __future__ import annotations

import argparse

from pathlib import Path
from statistics import mean
from time import perf_counter

from atpg_rust_bridge import load_miter_from_atpg_rust
from grover import run_grover_miter
from qw_skw import run_skw_miter


def get_benchmark(circuit_or_path: str) -> Path:
    """Restituisce il percorso del benchmark."""

    manual_path = Path(circuit_or_path).expanduser()

    if manual_path.is_file():

        benchmark = manual_path.resolve()

        if benchmark.suffix.lower() != ".bench":
            raise ValueError(
                f"Il file specificato non ha estensione .bench: {benchmark}"
            )

        return benchmark

    try:
        circuit_number = int(circuit_or_path)

        if circuit_number < 1:
            raise ValueError(
                "Il numero del circuito deve essere positivo."
            )

    except ValueError as e:
        raise ValueError(
            f"Benchmark non valido: {circuit_or_path}"
        ) from e

    repository_root = Path(__file__).resolve().parents[2]

    rust_root = repository_root / "atpg" / "atpg_rust"

    benchmark_dir = (
        rust_root / "benchmarks" / "converted_to_atlanta_iscas89"
    )

    if not benchmark_dir.is_dir():
        raise FileNotFoundError(
            f"Directory dei benchmark non trovata: {benchmark_dir}"
        )

    for prefix in ("c", "s"):

        candidate = (
            benchmark_dir
            / f"{prefix}{circuit_number}_to_iscas89_atlanta.bench"
        )

        if candidate.is_file():
            return candidate

    raise FileNotFoundError(
        f"Nessun benchmark trovato per il circuito {circuit_number}."
    )


def get_arguments():

    parser = argparse.ArgumentParser(
        description=(
            "Esegue Grover e Quantum Walk SKW su un fault miter "
            "esportato da Rust."
        )
    )

    parser.add_argument(
        "benchmark",
        nargs="?",
        help="Numero del circuito oppure percorso del file .bench.",
    )

    parser.add_argument(
        "fault",
        nargs="?",
        type=int,
        help=(
            "Numero del fault da analizzare (a partire da 1). "
            "Se omesso, vengono analizzati tutti i fault."
        ),
    )

    args = parser.parse_args()

    if args.fault is not None and args.fault < 1:
        parser.error(
            "Il numero del fault deve essere maggiore o uguale a 1."
        )

    # Modalità interattiva.
    if args.benchmark is None:

        circuit_or_path = input(
            "Numero del circuito oppure percorso del file .bench: "
        ).strip()

        if not circuit_or_path:
            parser.error("Nessun benchmark specificato.")

        benchmark = get_benchmark(circuit_or_path)

        fault_input = input(
            "Numero del fault (Invio per provare tutti i fault): "
        ).strip()

        if fault_input:

            try:
                fault_number = int(fault_input)

                if fault_number < 1:
                    raise ValueError

            except ValueError:
                parser.error("Numero del fault non valido.")

        else:
            fault_number = None

    else:

        benchmark = get_benchmark(args.benchmark)
        fault_number = args.fault

    return benchmark, fault_number


def run_fault(
    benchmark: Path,
    fault_number: int,
    miter=None,
    miter_seconds: float = 0.0,
) -> dict:
    """Esegue Grover e Quantum Walk SKW su un singolo fault."""

    # Caricamento del miter.
    if miter is None:

        print(
            f"[Blocco 1] Fault {fault_number}: caricamento miter Rust...",
            flush=True,
        )
        start = perf_counter()

        miter = load_miter_from_atpg_rust(
            benchmark,
            fault_index=fault_number - 1,
            enumerate_solutions=False,
        )

        miter_seconds = perf_counter() - start
        print(
            f"[Blocco 1] Fault {fault_number}: miter caricato "
            f"in {miter_seconds:.3f} s.",
            flush=True,
        )

    # Identificativo del fault.
    fault_label = (
        f"{miter.fault['wire']} /{miter.fault['stuck_at']}"
    )

    print("\n" + "=" * 65)
    print(f"Analisi fault {fault_number}: {fault_label}")
    print("=" * 65)

    # -------------------------
    # GROVER
    # -------------------------

    print(f"[Blocco 1] Fault {fault_number}: avvio Grover...", flush=True)
    start = perf_counter()

    grover_result = run_grover_miter(
        miter.good,
        miter.faulty,
        miter.solution_assignments,
        simulator="aer",
        aer_method="statevector",
        exact_search=True,
    )

    grover_seconds = perf_counter() - start
    print(
        f"[Blocco 1] Fault {fault_number}: Grover completato "
        f"in {grover_seconds:.3f} s.",
        flush=True,
    )

    # -------------------------
    # Quantum Walk SKW
    # -------------------------

    print(
        f"[Blocco 1] Fault {fault_number}: avvio Quantum Walk SKW...",
        flush=True,
    )
    start = perf_counter()

    skw_result = run_skw_miter(
        miter.good,
        miter.faulty,
        miter.solution_assignments,
        simulator="aer",
        aer_method="statevector",
        exact_search=True,
    )

    skw_seconds = perf_counter() - start
    print(
        f"[Blocco 1] Fault {fault_number}: Quantum Walk SKW completato "
        f"in {skw_seconds:.3f} s.",
        flush=True,
    )

    exact_assignment = None

    # -------------------------
    # RISULTATI
    # -------------------------

    print(f"\nNetlist: {benchmark}")
    print(f"Fault: {fault_label}")

    for name, result in (
        ("Grover", grover_result),
        ("SKW", skw_result),
    ):

        print(f"\n{name}")
        if result.get("search_status") == "aborted":
            print(
                "  esito: aborted dopo",
                f"{result['search_attempts']}/{result['max_search_attempts']} tentativi; "
                "non è una prova di undetectability",
            )
        elif result.get("search_status") == "found":
            print("  esito: pattern di rilevamento trovato e verificato")

        print(
            "  ingressi nel cono:",
            result["n_variables"],
        )

        print(
            "  uscite confrontate:",
            result["n_outputs"],
        )

        print(
            "  assegnamenti di rilevamento:",
            (
                result["solution_assignments"]
                if result["solution_assignments"] is not None
                else "non calcolati"
            ),
        )

        iteration_label = (
            "iterazione migliore"
            if result["best_iteration"] is not None
            else "iterazione campionata"
        )
        iteration_value = (
            result["best_iteration"]
            if result["best_iteration"] is not None
            else result.get("sampled_iteration", "N/D")
        )
        print(f"  {iteration_label}:", iteration_value)
        if result.get("iteration_interval") is not None:
            print(
                "  intervallo usato per t:",
                result["iteration_interval"],
            )

        print(
            "  probabilita' di successo:",
            (
                result["success_probability"]
                if result["success_probability"] is not None
                else "non stimata (K ignoto)"
            ),
        )

        print(
            (
                "  assegnamento che rileva il fault:"
                if result.get("iteration_strategy") is not None
                else "  assegnamento migliore:"
            ),
            (
                result["best_assignment"]
                if result["best_assignment"] is not None
                else "nessun assegnamento rilevante campionato"
            ),
        )
        if result.get("sampled_assignment") is not None:
            print(
                "  tentativi di ricerca:",
                result["search_attempts"],
            )
            print(
                "  assegnamento campionato:",
                result["sampled_assignment"],
            )
            print(
                "  il campione misurato rileva il fault:",
                "si" if result["sample_detected"] else "no",
            )
            if result.get("neighbor_detected"):
                print(
                    "  il fault e' rilevato da un vicino a distanza 1:",
                    result["detected_assignment"],
                )
        exact_metrics = result.get("exact_metrics")
        if exact_metrics is not None:
            print(
                "  probabilita' teorica condizionata a K corretto:",
                exact_metrics["conditional_theoretical_success_probability"],
            )
            print(
                "  probabilita' simulata:",
                exact_metrics["simulated_success_probability"],
            )
            print("  query oracolo:", exact_metrics["oracle_queries"])
            print("  qubit:", exact_metrics["n_qubits"])
            print("  porte:", exact_metrics["gate_count"])
            print("  circuit depth:", exact_metrics["circuit_depth"])
            print("  tempo simulazione:", exact_metrics["simulation_seconds"])
            counting = exact_metrics.get("counting")
            if counting is not None:
                print(
                    "  quantum counting (K, confidenza):",
                    counting["estimated_solutions"],
                    counting["confidence_lower_bound"],
                )
                print(
                    "  costo counting (query, tempo):",
                    counting["oracle_queries"],
                    counting["simulation_seconds"],
                )

    # -------------------------
    # TEMPI SINGOLO FAULT
    # -------------------------

    print("\nTempi wall-clock (simulazione CPU)")

    print(
        f"  Preparazione miter Rust: {miter_seconds:.6f} s"
    )

    print(f"  Grover: {grover_seconds:.6f} s")
    print(f"  Quantum Walk SKW: {skw_seconds:.6f} s")

    if grover_seconds < skw_seconds:

        if grover_seconds > 0:
            print(
                f"  Grover piu' rapido di "
                f"{skw_seconds / grover_seconds:.2f}x"
            )

    elif skw_seconds < grover_seconds:

        if skw_seconds > 0:
            print(
                f"  Quantum Walk SKW piu' rapido di "
                f"{grover_seconds / skw_seconds:.2f}x"
            )

    else:
        print("  Tempi uguali nella risoluzione del timer.")

    if miter.solution_assignments is not None:
        search_status = (
            "found" if miter.solution_assignments else "undetectable"
        )
    elif any(result.get("search_status") == "found" for result in (
        grover_result,
        skw_result,
    )):
        search_status = "found"
    else:
        search_status = "inconclusive"

    grover_witness = grover_result.get("detected_assignment")
    if search_status == "found" and isinstance(grover_witness, str):
        exact_assignment = sum(
            int(bit) << index
            for index, bit in enumerate(grover_witness)
        )

    if search_status == "undetectable":
        if miter.solution_assignments is not None:
            print("\nEsito fault: undetectable (diagnostica Rust abilitata).")
    else:
        if exact_assignment is not None and grover_result.get("search_status") == "found":
            assignment_text = "".join(
                str((exact_assignment >> bit) & 1)
                for bit in range(len(miter.good.inputs))
            )
            print(
                "\nEsito fault: pattern di rilevamento trovato e verificato "
                "da Grover:",
                assignment_text,
            )
        elif search_status == "found":
            print("\nEsito fault: pattern di rilevamento trovato.")
        else:
            print(
                "\nEsito fault: inconclusivo; quantum counting ha confidenza "
                "finita e SKW Exact non è dimostrato per questa geometria."
            )

    return {
        "fault_number": fault_number,
        "fault_label": fault_label,
        "search_status": search_status,
        "exact_assignment": exact_assignment,
        "miter_seconds": miter_seconds,
        "grover_seconds": grover_seconds,
        "skw_seconds": skw_seconds,
    }


def print_final_summary(
    results: list[dict],
    benchmark: Path,
) -> None:
    """Stampa la tabella comparativa e il resoconto finale."""

    if not results:
        print("\nNessun risultato disponibile.")
        return

    print("\n")
    print("=" * 100)
    print("Riepilogo finale: Grover VS Quantum Walk SKW")
    print("=" * 100)

    # Nome del benchmark.
    print(f"\nBenchmark analizzato: {benchmark.name}")

    # Intestazione tabella.
    header = (
        f"{'Fault':<10}"
        f"{'Identificativo':<22}"
        f"{'Esito':<16}"
        f"{'Grover (s)':>15}"
        f"{'QW SKW (s)':>15}"
        f"{'QW SKW/Grover':>15}"
        f"{'Piu rapido':>17}"
    )

    print("\n" + header)
    print("-" * 116)

    for result in results:

        grover_time = result["grover_seconds"]
        skw_time = result["skw_seconds"]
        status_label = {
            "found": "pattern trovato",
            "aborted": "aborted",
            "undetectable": "undetectable",
            "inconclusive": "inconclusivo",
        }[result["search_status"]]

        # Rapporto tra i tempi.
        if grover_time > 0:
            ratio = skw_time / grover_time
        else:
            ratio = None

        # Determina l'algoritmo più rapido.
        if grover_time < skw_time:
            faster = "Grover"

        elif skw_time < grover_time:
            faster = "Quantum Walk SKW"

        else:
            faster = "Pari"

        ratio_text = (
            f"{ratio:.2f}x"
            if ratio is not None
            else "N/D"
        )

        print(
            f"{result['fault_number']:<10}"
            f"{result['fault_label']:<22}"
            f"{status_label:<16}"
            f"{grover_time:>15.6f}"
            f"{skw_time:>15.6f}"
            f"{ratio_text:>15}"
            f"{faster:>17}"
        )

    print("-" * 116)

    # -------------------------
    # CALCOLO MEDIE E TOTALI
    # -------------------------

    grover_times = [
        result["grover_seconds"]
        for result in results
    ]

    skw_times = [
        result["skw_seconds"]
        for result in results
    ]

    miter_times = [
        result["miter_seconds"]
        for result in results
    ]
    avg_grover = mean(grover_times)
    avg_skw = mean(skw_times)
    avg_miter = mean(miter_times)

    total_grover = sum(grover_times)
    total_skw = sum(skw_times)
    total_miter = sum(miter_times)

    print("\nSTATISTICHE GENERALI")
    print("-" * 65)

    print(f"Benchmark:                       {benchmark.name}")
    print(f"Fault analizzati:                {len(results)}")
    print(
        "Fault classificati aborted:      ",
        sum(1 for result in results if result["search_status"] == "aborted"),
    )
    print(
        "Fault undetectable (certificati): ",
        sum(
            1
            for result in results
            if result["search_status"] == "undetectable"
        ),
    )

    print(f"Tempo medio preparazione miter:  {avg_miter:.6f} s")
    print(f"Tempo medio Grover:              {avg_grover:.6f} s")
    print(f"Tempo medio Quantum Walk SKW:                 {avg_skw:.6f} s")

    print()

    print(f"Tempo totale preparazione:       {total_miter:.6f} s")
    print(f"Tempo totale Grover:             {total_grover:.6f} s")
    print(f"Tempo totale Quantum Walk SKW:                {total_skw:.6f} s")

    # -------------------------
    # CONFRONTO MEDIO
    # -------------------------

    print("\nCONFRONTO TRA GLI APPROCCI")
    print("-" * 65)

    if avg_grover < avg_skw:

        if avg_grover > 0:

            ratio = avg_skw / avg_grover

            print(
                f"Grover e' mediamente piu' veloce di {ratio:.2f}x."
            )

            print(
                f"Risparmio medio per fault: "
                f"{avg_skw - avg_grover:.6f} s."
            )

        else:

            print("Grover presenta un tempo medio nullo.")

    elif avg_skw < avg_grover:

        if avg_skw > 0:

            ratio = avg_grover / avg_skw

            print(
                f"Quantum Walk SKW e' mediamente piu' veloce di {ratio:.2f}x."
            )

            print(
                f"Risparmio medio per fault: "
                f"{avg_grover - avg_skw:.6f} s."
            )

        else:

            print("Quantum Walk SKW presenta un tempo medio nullo.")

    else:

        print("I due algoritmi hanno lo stesso tempo medio.")

    if avg_grover > 0:

        print(
            f"\nRapporto medio Quantum Walk SKW/Grover: "
            f"{avg_skw / avg_grover:.4f}"
        )

    # -------------------------
    # CONFRONTO DEI TEMPI TOTALI
    # -------------------------

    print("\nCONFRONTO DEI TEMPI TOTALI")
    print("-" * 65)

    if total_grover < total_skw:

        print(
            f"Grover ha risparmiato complessivamente "
            f"{total_skw - total_grover:.6f} s."
        )

    elif total_skw < total_grover:

        print(
            f"Quantum Walk SKW ha risparmiato complessivamente "
            f"{total_grover - total_skw:.6f} s."
        )

    else:

        print("I tempi totali sono uguali.")

    # -------------------------
    # DISTRIBUZIONE DEI RISULTATI
    # -------------------------

    grover_wins = sum(
        1 for result in results
        if result["grover_seconds"] < result["skw_seconds"]
    )

    skw_wins = sum(
        1 for result in results
        if result["skw_seconds"] < result["grover_seconds"]
    )

    ties = len(results) - grover_wins - skw_wins

    print("\nDISTRIBUZIONE DELLE PRESTAZIONI")
    print("-" * 65)

    print(f"Fault in cui Grover e' piu' veloce: {grover_wins}")
    print(f"Fault in cui Quantum Walk SKW e' piu' veloce:    {skw_wins}")
    print(f"Fault con tempi uguali:             {ties}")

    # -------------------------
    # RESOCONTO FINALE
    # -------------------------

    print("\n" + "=" * 100)
    print("RESOCONTO FINALE")
    print("=" * 100)

    print(f"Benchmark analizzato: {benchmark.name}")

    if avg_grover < avg_skw:
        faster_name = "Grover"

    elif avg_skw < avg_grover:
        faster_name = "Quantum Walk SKW"

    else:
        faster_name = "Nessuno dei due"

    print(
        f"\nSu {len(results)} fault analizzati, "
        f"{faster_name} presenta il tempo medio di esecuzione inferiore."
    )

    if avg_grover > 0:

        print(
            f"Il rapporto Quantum Walk SKW/Grover e' "
            f"{avg_skw / avg_grover:.4f}: "
            "un valore maggiore di 1 indica un vantaggio temporale "
            "per Grover, mentre un valore minore di 1 indica "
            "un vantaggio per Quantum Walk SKW."
        )

    print(
        "\nNota: il confronto riguarda esclusivamente i tempi "
        "di esecuzione delle simulazioni CPU. "
        "La preparazione dei miter Rust e' riportata separatamente."
    )

    print("=" * 100)


def main() -> None:

    benchmark, fault_number = get_arguments()

    print(f"\nBenchmark selezionato: {benchmark}")

    # Caricamento del primo miter per conoscere il numero totale.
    print(
        "[Blocco 1] Caricamento del primo miter per contare i fault...",
        flush=True,
    )
    miter_start = perf_counter()
    first_miter = load_miter_from_atpg_rust(
        benchmark,
        fault_index=0,
        enumerate_solutions=False,
    )
    first_miter_seconds = perf_counter() - miter_start

    total_faults = first_miter.total_faults

    print(f"Numero totale di fault: {total_faults}")
    print(
        f"[Blocco 1] Primo miter caricato in {first_miter_seconds:.3f} s.",
        flush=True,
    )

    results = []

    # -------------------------
    # SINGOLO FAULT
    # -------------------------

    if fault_number is not None:

        if fault_number > total_faults:

            raise ValueError(
                f"Fault {fault_number} non valido. "
                f"Il benchmark contiene {total_faults} fault."
            )

        miter = (
            first_miter
            if fault_number == 1
            else None
        )

        result = run_fault(
            benchmark,
            fault_number,
            miter=miter,
            miter_seconds=(
                first_miter_seconds if fault_number == 1 else 0.0
            ),
        )

        results.append(result)

    # -------------------------
    # TUTTI I FAULT
    # -------------------------

    else:

        print("\nModalita': analisi di tutti i fault.")

        for fault_index in range(total_faults):

            current_fault = fault_index + 1
            print(
                f"\n[Blocco 1] Avanzamento fault "
                f"{current_fault}/{total_faults}.",
                flush=True,
            )

            # Riutilizza il primo miter già caricato.
            if fault_index == 0:
                miter = first_miter
            else:
                miter = None

            result = run_fault(
                benchmark,
                current_fault,
                miter=miter,
                miter_seconds=(
                    first_miter_seconds if fault_index == 0 else 0.0
                ),
            )

            results.append(result)

        print(
            f"\nAnalisi completata: {len(results)} fault elaborati."
        )

    # -------------------------
    # RIEPILOGO FINALE
    # -------------------------

    print_final_summary(results, benchmark)


if __name__ == "__main__":
    main()
