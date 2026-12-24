from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from time import perf_counter
from typing import Any


BLOCK_1_DIR = Path(__file__).resolve().parents[1] / "blocco_1"
if str(BLOCK_1_DIR) not in sys.path:
    sys.path.insert(0, str(BLOCK_1_DIR))

from atpg_rust_bridge import RustMiter, load_miter_from_atpg_rust
from grover import enumerate_miter_solutions_quantum

from skw_analysis import analyze_skw
from test_cube_analysis import analyze_solution_geometry, enumerate_test_cubes


def get_benchmark(circuit_or_path: str) -> Path:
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
    except ValueError as error:
        raise ValueError(f"Benchmark non valido: {circuit_or_path}") from error
    if circuit_number < 1:
        raise ValueError("Il numero del circuito deve essere positivo.")

    repository_root = Path(__file__).resolve().parents[2]
    benchmark_dir = (
        repository_root
        / "atpg"
        / "atpg_rust"
        / "benchmarks"
        / "converted_to_atlanta_iscas89"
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


def _assignment_string(assignment: int, n_variables: int) -> str:
    return "".join(
        str((assignment >> index) & 1)
        for index in range(n_variables)
    )


def analyze_fault(
    fault_number: int,
    miter: RustMiter,
    miter_seconds: float,
    max_walk_inputs: int,
    max_secular_solutions: int,
    max_steps: int,
) -> dict[str, Any]:
    n_variables = len(miter.good.inputs)
    print(
        f"[Blocco 2] Fault {fault_number}: enumerazione quantistica "
        "delle soluzioni...",
        flush=True,
    )
    enumeration_start = perf_counter()
    quantum_enumeration = enumerate_miter_solutions_quantum(
        miter.good,
        miter.faulty,
    )
    quantum_enumeration_seconds = perf_counter() - enumeration_start
    raw_assignments = quantum_enumeration.get("solution_assignments")
    if not isinstance(raw_assignments, list) or any(
        not isinstance(assignment, int) or isinstance(assignment, bool)
        for assignment in raw_assignments
    ):
        raise RuntimeError(
            "L'enumerazione quantistica non ha restituito un insieme "
            "valido di assegnamenti."
        )
    assignments = tuple(raw_assignments)
    print(
        f"[Blocco 2] Fault {fault_number}: enumerazione completata "
        f"in {quantum_enumeration_seconds:.3f} s "
        f"({len(assignments)} soluzioni).",
        flush=True,
    )
    print(
        f"[Blocco 2] Fault {fault_number}: analisi cubi e geometria...",
        flush=True,
    )
    cubes = enumerate_test_cubes(n_variables, assignments)
    geometry = analyze_solution_geometry(n_variables, assignments, cubes)

    if n_variables <= max_walk_inputs:
        print(
            f"[Blocco 2] Fault {fault_number}: simulazione SKW "
            f"(L={n_variables}, max_steps={max_steps})...",
            flush=True,
        )
        walk = analyze_skw(
            n_variables,
            assignments,
            max_marked_solutions=max_secular_solutions,
            max_steps=max_steps,
        )
        print(
            f"[Blocco 2] Fault {fault_number}: simulazione SKW completata.",
            flush=True,
        )
    else:
        print(
            f"[Blocco 2] Fault {fault_number}: SKW saltato "
            f"(L={n_variables} oltre il limite {max_walk_inputs}).",
            flush=True,
        )
        walk = {
            "status": "walk_input_limit",
            "max_walk_inputs": max_walk_inputs,
            "n_variables": n_variables,
        }

    return {
        "fault_number": fault_number,
        "fault": miter.fault,
        "status": "analyzed",
        "detectability": "detectable" if assignments else "undetectable",
        "miter_seconds": miter_seconds,
        "n_variables": n_variables,
        "n_positions": 1 << n_variables,
        "solution_count": len(assignments),
        "solution_source": (
            "single_grover_with_exhaustive_classical_completion"
        ),
        "solution_assignments": [
            _assignment_string(assignment, n_variables)
            for assignment in assignments
        ],
        "quantum_enumeration_seconds": quantum_enumeration_seconds,
        "quantum_enumeration": {
            key: value
            for key, value in quantum_enumeration.items()
            if key != "solution_assignments"
        },
        "test_cubes": [
            cube.to_json(miter.good.inputs)
            for cube in cubes
        ],
        "geometry": geometry,
        "skw": walk,
    }


def _is_unobservable_fault(error: RuntimeError) -> bool:
    return "does not reach a primary output" in str(error)


def _fault_count_from_error(error: RuntimeError) -> int | None:
    match = re.search(
        r"Rust fault list contains (\d+) entries",
        str(error),
    )
    return int(match.group(1)) if match else None


def _load_fault(
    benchmark: Path,
    fault_index: int,
) -> tuple[RustMiter, float]:
    start = perf_counter()
    miter = load_miter_from_atpg_rust(
        benchmark,
        fault_index=fault_index,
        enumerate_solutions=False,
    )
    return miter, perf_counter() - start


def get_arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Enumera i test cube ATPG e confronta la previsione secolare "
            "con la dinamica del quantum walk SKW."
        )
    )
    parser.add_argument(
        "benchmark",
        nargs="?",
        default="17",
        help=(
            "Numero del circuito oppure percorso di un file .bench "
            "(default: 17/C17)."
        ),
    )
    parser.add_argument(
        "fault",
        nargs="?",
        type=int,
        help="Numero del fault (a partire da 1); se omesso, li analizza tutti.",
    )
    parser.add_argument(
        "--max-walk-inputs",
        type=int,
        default=12,
        help=(
            "Massimo numero di ingressi del cono per la simulazione esatta "
            "SKW (default: 12)."
        ),
    )
    parser.add_argument(
        "--max-secular-solutions",
        type=int,
        default=64,
        help=(
            "Massimo K per risolvere la matrice secolare densa "
            "(default: 64)."
        ),
    )
    parser.add_argument(
        "--max-steps",
        type=int,
        default=1000,
        help="Orizzonte massimo della simulazione SKW (default: 1000).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Percorso JSON di output (default: blocco_2/risultati/...).",
    )
    args = parser.parse_args(argv)
    if args.fault is not None and args.fault < 1:
        parser.error("Il numero del fault deve essere maggiore o uguale a 1.")
    if args.max_walk_inputs < 1:
        parser.error("--max-walk-inputs deve essere positivo.")
    if args.max_secular_solutions < 1:
        parser.error("--max-secular-solutions deve essere positivo.")
    if args.max_steps < 0:
        parser.error("--max-steps deve essere non negativo.")
    return args


def run_pipeline(args: argparse.Namespace) -> dict[str, Any]:
    benchmark = get_benchmark(args.benchmark)
    print(f"[Blocco 2] Benchmark: {benchmark}", flush=True)
    reports: list[dict[str, Any]] = []
    total_faults: int | None = None

    if args.fault is not None:
        print(
            f"[Blocco 2] Caricamento fault {args.fault}...",
            flush=True,
        )
        try:
            miter, elapsed = _load_fault(benchmark, args.fault - 1)
        except RuntimeError as error:
            if _is_unobservable_fault(error):
                reports.append(
                    {
                        "fault_number": args.fault,
                        "status": "not_observable_at_primary_outputs",
                        "reason": str(error),
                    }
                )
                total_faults = None
            else:
                raise
        else:
            total_faults = miter.total_faults
            print(
                f"[Blocco 2] Fault {args.fault}: miter caricato "
                f"in {elapsed:.3f} s; avvio analisi.",
                flush=True,
            )
            reports.append(
                analyze_fault(
                    args.fault,
                    miter,
                    elapsed,
                    args.max_walk_inputs,
                    args.max_secular_solutions,
                    args.max_steps,
                )
            )
    else:
        fault_index = 0
        while total_faults is None or fault_index < total_faults:
            print(
                f"[Blocco 2] Caricamento fault {fault_index + 1}"
                f"{f'/{total_faults}' if total_faults is not None else ''}...",
                flush=True,
            )
            try:
                miter, elapsed = _load_fault(benchmark, fault_index)
            except RuntimeError as error:
                if _is_unobservable_fault(error):
                    reports.append(
                        {
                            "fault_number": fault_index + 1,
                            "status": "not_observable_at_primary_outputs",
                            "reason": str(error),
                        }
                    )
                    fault_index += 1
                    continue
                fault_count = _fault_count_from_error(error)
                if fault_count is not None:
                    total_faults = fault_count
                    break
                raise

            total_faults = miter.total_faults
            print(
                f"[Blocco 2] Fault {fault_index + 1}/{total_faults}: "
                f"miter caricato in {elapsed:.3f} s; avvio analisi.",
                flush=True,
            )
            reports.append(
                analyze_fault(
                    fault_index + 1,
                    miter,
                    elapsed,
                    args.max_walk_inputs,
                    args.max_secular_solutions,
                    args.max_steps,
                )
            )
            fault_index += 1

    return {
        "format_version": 1,
        "benchmark": str(benchmark),
        "total_faults": total_faults,
        "faults_reported": len(reports),
        "faults": reports,
    }


def print_summary(report: dict[str, Any], output_path: Path) -> None:
    faults = report["faults"]
    analyzed_count = sum(
        fault.get("status") == "analyzed"
        for fault in faults
    )
    unobservable_count = sum(
        fault.get("status") == "not_observable_at_primary_outputs"
        for fault in faults
    )
    undetectable_count = sum(
        fault.get("detectability") == "undetectable"
        for fault in faults
    )
    other_count = len(faults) - analyzed_count - unobservable_count

    print("Riepilogo esecuzione Blocco 2")
    print(f"Benchmark: {report['benchmark']}")
    if report["total_faults"] is not None:
        print(f"Fault nel benchmark: {report['total_faults']}")
    print(
        f"Fault riportati: {len(faults)} | "
        f"analizzati: {analyzed_count} | "
        f"undetectable: {undetectable_count} | "
        f"non osservabili: {unobservable_count} | "
        f"altri stati: {other_count}"
    )
    print(f"Risultati JSON: {output_path}")
    print()
    print(
        f"{'Fault':>5}  {'Stato':<39} {'K':>5} {'Cubi':>5} "
        f"{'Secolare':<20} {'t migliore':>10} {'P max':>10}"
    )
    print("-" * 105)

    for fault in faults:
        analysis_status = fault.get("status", "sconosciuto")
        status = (
            fault.get("detectability", analysis_status)
            if analysis_status == "analyzed"
            else analysis_status
        )
        if analysis_status == "analyzed":
            skw = fault.get("skw", {})
            secular = skw.get("secular_prediction", {})
            simulation = skw.get("simulation", {})
            secular_status = secular.get("status", skw.get("status", "N/D"))
            best_iteration = simulation.get(
                "best_iteration_in_window",
                "N/D",
            )
            best_probability = simulation.get(
                "best_success_probability_in_window"
            )
            probability_text = (
                f"{best_probability:.6f}"
                if isinstance(best_probability, (int, float))
                else "N/D"
            )
            solution_count = str(fault.get("solution_count", "N/D"))
            cube_count = str(len(fault.get("test_cubes", [])))
            iteration_text = str(best_iteration)
        else:
            secular_status = "-"
            solution_count = "-"
            cube_count = "-"
            iteration_text = "-"
            probability_text = "-"

        print(
            f"{fault.get('fault_number', 'N/D'):>5}  "
            f"{status:<39} {solution_count:>5} {cube_count:>5} "
            f"{secular_status:<20} {iteration_text:>10} "
            f"{probability_text:>10}"
        )


def main() -> None:
    args = get_arguments()
    report = run_pipeline(args)

    output_path = args.output
    if output_path is None:
        output_dir = Path(__file__).resolve().parent / "risultati"
        fault_suffix = f"_fault{args.fault}" if args.fault is not None else "_all"
        output_path = output_dir / (
            f"{Path(report['benchmark']).stem}{fault_suffix}_blocco2.json"
        )
    output_path = output_path.expanduser().resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as output_file:
        json.dump(report, output_file, indent=2, ensure_ascii=False)
        output_file.write("\n")

    print_summary(report, output_path)


if __name__ == "__main__":
    main()
