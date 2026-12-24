from __future__ import annotations

import argparse
import json
import math
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from typing import Any, Callable

import numpy as np


BLOCK_DIR = Path(__file__).resolve().parent
BLOCK_1_DIR = BLOCK_DIR.parent / "blocco_1"
BLOCK_2_DIR = BLOCK_DIR.parent / "blocco_2"
for import_dir in (BLOCK_1_DIR, BLOCK_2_DIR):
    if str(import_dir) not in sys.path:
        sys.path.insert(0, str(import_dir))

from atpg_rust_bridge import RustMiter, load_miter_from_atpg_rust
from grover import enumerate_miter_solutions_quantum
from guided_walks import (
    guided_coin_states,
    lackadaisical_coin_state,
    simulate_coin_walk,
    static_scoap_coin,
)
from skw_analysis import simulate_skw
from test_cube_analysis import analyze_solution_geometry, enumerate_test_cubes
from walksat_baseline import run_miter_walksat


VARIANTS = ("lackadaisical", "static_weighted", "guided")


@dataclass(frozen=True)
class FaultExport:
    fault_number: int
    miter: RustMiter | None
    miter_seconds: float | None
    status: str
    reason: str | None = None
    solution_assignments: tuple[int, ...] | None = None
    quantum_enumeration: dict[str, object] | None = None
    quantum_enumeration_seconds: float | None = None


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

    repository_root = BLOCK_DIR.parents[1]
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


def _fault_count_from_error(error: RuntimeError) -> int | None:
    match = re.search(r"Rust fault list contains (\d+) entries", str(error))
    return int(match.group(1)) if match else None


def _is_unobservable_fault(error: RuntimeError) -> bool:
    return "does not reach a primary output" in str(error)


def _load_one_fault(benchmark: Path, fault_index: int) -> tuple[RustMiter, float]:
    start = perf_counter()
    miter = load_miter_from_atpg_rust(
        benchmark,
        fault_index=fault_index,
        enumerate_solutions=False,
    )
    return miter, perf_counter() - start


def _enumerate_fault_solutions(
    miter: RustMiter,
) -> tuple[tuple[int, ...], dict[str, object], float]:
    start = perf_counter()
    result = enumerate_miter_solutions_quantum(miter.good, miter.faulty)
    elapsed = perf_counter() - start
    raw_assignments = result.get("solution_assignments")
    if not isinstance(raw_assignments, list) or any(
        not isinstance(assignment, int) or isinstance(assignment, bool)
        for assignment in raw_assignments
    ):
        raise RuntimeError(
            "L'enumerazione quantistica non ha restituito un insieme "
            "valido di assegnamenti."
        )
    metadata = {
        key: value
        for key, value in result.items()
        if key != "solution_assignments"
    }
    return tuple(raw_assignments), metadata, elapsed


def load_fault_exports(
    benchmark: Path,
    fault_number: int | None,
) -> tuple[int | None, list[FaultExport]]:
    exports: list[FaultExport] = []
    total_faults: int | None = None

    if fault_number is not None:
        print(
            f"[Preparazione fault] Caricamento fault {fault_number}...",
            flush=True,
        )
        try:
            miter, elapsed = _load_one_fault(benchmark, fault_number - 1)
        except RuntimeError as error:
            if not _is_unobservable_fault(error):
                raise
            print(
                f"[Preparazione fault] Fault {fault_number}: "
                "non osservabile alle uscite primarie.",
                flush=True,
            )
            exports.append(
                FaultExport(
                    fault_number,
                    None,
                    None,
                    "not_observable_at_primary_outputs",
                    str(error),
                )
            )
        else:
            total_faults = miter.total_faults
            print(
                f"[Preparazione fault] Fault {fault_number}: miter caricato "
                f"in {elapsed:.3f} s; enumerazione soluzioni...",
                flush=True,
            )
            assignments, enumeration, enumeration_seconds = (
                _enumerate_fault_solutions(miter)
            )
            print(
                f"[Preparazione fault] Fault {fault_number}: "
                "enumerazione completata "
                f"in {enumeration_seconds:.3f} s "
                f"({len(assignments)} soluzioni).",
                flush=True,
            )
            exports.append(
                FaultExport(
                    fault_number,
                    miter,
                    elapsed,
                    "exported",
                    solution_assignments=assignments,
                    quantum_enumeration=enumeration,
                    quantum_enumeration_seconds=enumeration_seconds,
                )
            )
        return total_faults, exports

    fault_index = 0
    while total_faults is None or fault_index < total_faults:
        print(
            f"[Preparazione fault] Caricamento fault {fault_index + 1}"
            f"{f'/{total_faults}' if total_faults is not None else ''}...",
            flush=True,
        )
        try:
            miter, elapsed = _load_one_fault(benchmark, fault_index)
        except RuntimeError as error:
            if _is_unobservable_fault(error):
                print(
                    f"[Preparazione fault] Fault {fault_index + 1}: "
                    "non osservabile alle uscite primarie, salto.",
                    flush=True,
                )
                exports.append(
                    FaultExport(
                        fault_index + 1,
                        None,
                        None,
                        "not_observable_at_primary_outputs",
                        str(error),
                    )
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
            f"[Preparazione fault] Fault {fault_index + 1}/{total_faults}: "
            f"miter caricato in {elapsed:.3f} s; enumerazione soluzioni...",
            flush=True,
        )
        assignments, enumeration, enumeration_seconds = (
            _enumerate_fault_solutions(miter)
        )
        print(
            f"[Preparazione fault] Fault {fault_index + 1}/{total_faults}: "
            f"enumerazione completata in {enumeration_seconds:.3f} s "
            f"({len(assignments)} soluzioni).",
            flush=True,
        )
        exports.append(
            FaultExport(
                fault_index + 1,
                miter,
                elapsed,
                "exported",
                solution_assignments=assignments,
                quantum_enumeration=enumeration,
                quantum_enumeration_seconds=enumeration_seconds,
            )
        )
        fault_index += 1

    return total_faults, exports


def _assignment_string(assignment: int, n_variables: int) -> str:
    return "".join(
        str((assignment >> index) & 1)
        for index in range(n_variables)
    )


def _best_result(probabilities: list[float]) -> dict[str, Any]:
    best_iteration = int(np.argmax(probabilities))
    return {
        "steps_simulated": len(probabilities) - 1,
        "best_iteration": best_iteration,
        "best_success_probability": probabilities[best_iteration],
        "success_probabilities": probabilities,
    }


def _grover_probabilities(
    n_variables: int,
    solution_count: int,
    max_steps: int,
) -> list[float]:
    n_positions = 1 << n_variables
    if solution_count == 0:
        return [0.0] * (max_steps + 1)
    if solution_count == n_positions:
        return [1.0] * (max_steps + 1)
    theta = math.asin(math.sqrt(solution_count / n_positions))
    return [
        math.sin((2 * iteration + 1) * theta) ** 2
        for iteration in range(max_steps + 1)
    ]


def _base_fault_report(
    export: FaultExport,
    max_steps: int,
    max_walk_inputs: int,
    walksat_trials: int,
    walksat_noise: float,
    seed: int,
) -> dict[str, Any]:
    if export.miter is None:
        return {
            "fault_number": export.fault_number,
            "status": export.status,
            "reason": export.reason,
        }

    miter = export.miter
    if export.solution_assignments is None:
        raise RuntimeError(
            "Il fault non contiene il risultato dell'enumerazione "
            "quantistica."
        )
    assignments = export.solution_assignments
    n_variables = len(miter.good.inputs)
    cubes = enumerate_test_cubes(n_variables, assignments)
    geometry = analyze_solution_geometry(n_variables, assignments, cubes)
    base: dict[str, Any] = {
        "fault_number": export.fault_number,
        "fault": miter.fault,
        "status": "analyzed",
        "detectability": "detectable" if assignments else "undetectable",
        "miter_seconds": export.miter_seconds,
        "n_variables": n_variables,
        "n_positions": 1 << n_variables,
        "solution_count": len(assignments),
        "solution_source": (
            "single_grover_with_exhaustive_classical_completion"
        ),
        "solution_assignments": [
            _assignment_string(value, n_variables)
            for value in assignments
        ],
        "quantum_enumeration": export.quantum_enumeration,
        "quantum_enumeration_seconds": export.quantum_enumeration_seconds,
        "test_cubes": [
            cube.to_json(miter.good.inputs)
            for cube in cubes
        ],
        "geometry": geometry,
    }
    grover = _best_result(
        _grover_probabilities(n_variables, len(assignments), max_steps)
    )
    print(
        f"[Blocco 3] Fault {export.fault_number}: avvio baseline WalkSAT "
        f"({walksat_trials} prove)...",
        flush=True,
    )
    walksat = run_miter_walksat(
        miter.good,
        miter.faulty,
        walksat_trials,
        max_steps,
        walksat_noise,
        seed + export.fault_number,
    )
    print(
        f"[Blocco 3] Fault {export.fault_number}: baseline WalkSAT completata.",
        flush=True,
    )
    if n_variables <= max_walk_inputs:
        print(
            f"[Blocco 3] Fault {export.fault_number}: simulazione baseline "
            f"SKW (L={n_variables}, max_steps={max_steps})...",
            flush=True,
        )
        skw: dict[str, Any] = _best_result(
            simulate_skw(n_variables, assignments, max_steps)
        )
        print(
            f"[Blocco 3] Fault {export.fault_number}: baseline SKW completata.",
            flush=True,
        )
    else:
        skw = {
            "status": "walk_input_limit",
            "max_walk_inputs": max_walk_inputs,
        }
        base["simulation_status"] = {
            "status": "walk_input_limit",
            "max_walk_inputs": max_walk_inputs,
        }
    base["baselines"] = {
        "skw": skw,
        "grover": grover,
        "walksat": walksat,
    }
    return base


def _variant_result(
    variant: str,
    export: FaultExport,
    base: dict[str, Any],
    args: argparse.Namespace,
) -> dict[str, Any]:
    report = dict(base)
    if base.get("status") != "analyzed":
        return report
    if "simulation_status" in base:
        report["walk"] = base["simulation_status"]
        return report

    miter = export.miter
    if miter is None or export.solution_assignments is None:
        raise RuntimeError("Esportazione miter incompleta.")
    n_variables = len(miter.good.inputs)
    assignments = export.solution_assignments

    print(
        f"[Blocco 3] Fault {export.fault_number}: avvio variante {variant} "
        f"(L={n_variables}, max_steps={args.max_steps})...",
        flush=True,
    )
    if variant == "lackadaisical":
        coin = lackadaisical_coin_state(n_variables, args.loop_weight)
        probabilities = simulate_coin_walk(
            n_variables,
            assignments,
            args.max_steps,
            coin,
            loop_direction=True,
        )
        coin_report = {
            "loop_weight": args.loop_weight,
            "coin_probability_weights": [
                float(value * value) for value in coin
            ],
            "operator": "2|w_loop><w_loop|-I; loop direction shifts to self",
        }
    elif variant == "static_weighted":
        coin, scoap_report = static_scoap_coin(
            miter.good,
            miter.faulty,
        )
        probabilities = simulate_coin_walk(
            n_variables,
            assignments,
            args.max_steps,
            coin,
        )
        coin_report = {
            "weight_source": (
                "inverse normalized mean SCOAP difficulty over good/faulty "
                "circuits"
            ),
            "coin_probability_weights": [
                float(value * value) for value in coin
            ],
            "inputs": scoap_report,
            "operator": "2|w><w|-I; same coin at every position",
        }
    elif variant == "guided":
        coin_states, guidance = guided_coin_states(
            miter.good,
            miter.faulty,
            n_variables,
            assignments,
        )
        probabilities = simulate_coin_walk(
            n_variables,
            assignments,
            args.max_steps,
            coin_states,
        )
        coin_report = {
            **guidance,
            "operator": "2|w(x)><w(x)|-I; position-dependent coin",
        }
    else:
        raise ValueError(f"Variante sconosciuta: {variant}")

    report["coin"] = coin_report
    report["walk"] = _best_result(probabilities)
    report["simulation_status"] = {"status": "simulated"}
    print(
        f"[Blocco 3] Fault {export.fault_number}: variante {variant} "
        "completata.",
        flush=True,
    )
    return report


def _build_variant_report(
    variant: str,
    benchmark: Path,
    total_faults: int | None,
    exports: list[FaultExport],
    args: argparse.Namespace,
    common: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    if common is None:
        common = [
            _base_fault_report(
                export,
                args.max_steps,
                args.max_walk_inputs,
                args.walksat_trials,
                args.walksat_noise,
                args.seed,
            )
            for export in exports
        ]
    faults = [
        _variant_result(variant, export, base, args)
        for export, base in zip(exports, common)
    ]
    return {
        "format_version": 1,
        "block": 3,
        "variant": variant,
        "benchmark": str(benchmark),
        "total_faults": total_faults,
        "faults_reported": len(faults),
        "configuration": {
            "max_walk_inputs": args.max_walk_inputs,
            "max_steps": args.max_steps,
            "loop_weight": args.loop_weight,
            "walksat_trials": args.walksat_trials,
            "walksat_noise": args.walksat_noise,
            "seed": args.seed,
        },
        "faults": faults,
    }


def _write_json(report: dict[str, Any], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as output_file:
        json.dump(report, output_file, indent=2, ensure_ascii=False)
        output_file.write("\n")
    return path.resolve()


def _result_path(
    args: argparse.Namespace,
    benchmark: Path,
    suffix: str,
) -> Path:
    fault_suffix = f"_fault{args.fault}" if args.fault is not None else "_all"
    return args.output_dir / (
        f"{benchmark.stem}{fault_suffix}_{suffix}_blocco3.json"
    )


def print_variant_summary(
    report: dict[str, Any],
    output_path: Path,
) -> None:
    analyzed = sum(
        fault.get("status") == "analyzed"
        for fault in report["faults"]
    )
    print(f"Variante: {report['variant']}")
    print(f"Benchmark: {report['benchmark']}")
    print(
        f"Fault riportati: {report['faults_reported']} | "
        f"analizzati: {analyzed}"
    )
    print(f"Risultati JSON: {output_path}")
    print(
        f"{'Fault':>5} {'K':>5} {'Esito':<12} {'Iter. best':>11} {'P walk':>10} "
        f"{'P SKW':>10} {'P Grover':>10} {'WalkSAT':>9}"
    )
    print("-" * 86)
    for fault in report["faults"]:
        if fault.get("status") != "analyzed":
            print(f"{fault.get('fault_number', '-'):>5} {fault.get('status')}")
            continue
        walk = fault.get("walk", {})
        baselines = fault.get("baselines", {})
        skw = baselines.get("skw", {})
        grover = baselines.get("grover", {})
        walksat = baselines.get("walksat", {})
        walk_probability = walk.get("best_success_probability")
        skw_probability = skw.get("best_success_probability")
        grover_probability = grover.get("best_success_probability")
        print(
            f"{fault['fault_number']:>5} "
            f"{fault['solution_count']:>5} "
            f"{fault['detectability']:<12} "
            f"{str(walk.get('best_iteration', 'N/D')):>11} "
            f"{_format_probability(walk_probability):>10} "
            f"{_format_probability(skw_probability):>10} "
            f"{_format_probability(grover_probability):>10} "
            f"{_format_percentage(walksat.get('success_rate')):>9}"
        )


def _format_probability(value: object) -> str:
    if isinstance(value, (int, float)):
        return f"{value:.6f}"
    return "N/D"


def _format_percentage(value: object) -> str:
    if isinstance(value, (int, float)):
        return f"{100 * value:.1f}%"
    return "N/D"


def _run_named_main(
    variant: str,
    args: argparse.Namespace,
    benchmark: Path | None = None,
    total_faults: int | None = None,
    exports: list[FaultExport] | None = None,
    common: list[dict[str, Any]] | None = None,
    write_output: bool = True,
) -> dict[str, Any]:
    if benchmark is None:
        benchmark = get_benchmark(args.benchmark)
    if exports is None:
        total_faults, exports = load_fault_exports(benchmark, args.fault)
    report = _build_variant_report(
        variant,
        benchmark,
        total_faults,
        exports,
        args,
        common,
    )
    if write_output:
        path = _result_path(args, benchmark, variant)
        _write_json(report, path)
        print_variant_summary(report, path.resolve())
    return report


def main_lackadaisical(
    args: argparse.Namespace,
    benchmark: Path | None = None,
    total_faults: int | None = None,
    exports: list[FaultExport] | None = None,
    common: list[dict[str, Any]] | None = None,
    write_output: bool = True,
) -> dict[str, Any]:
    return _run_named_main(
        "lackadaisical",
        args,
        benchmark,
        total_faults,
        exports,
        common,
        write_output,
    )


def main_static_weighted(
    args: argparse.Namespace,
    benchmark: Path | None = None,
    total_faults: int | None = None,
    exports: list[FaultExport] | None = None,
    common: list[dict[str, Any]] | None = None,
    write_output: bool = True,
) -> dict[str, Any]:
    return _run_named_main(
        "static_weighted",
        args,
        benchmark,
        total_faults,
        exports,
        common,
        write_output,
    )


def main_guided(
    args: argparse.Namespace,
    benchmark: Path | None = None,
    total_faults: int | None = None,
    exports: list[FaultExport] | None = None,
    common: list[dict[str, Any]] | None = None,
    write_output: bool = True,
) -> dict[str, Any]:
    return _run_named_main(
        "guided",
        args,
        benchmark,
        total_faults,
        exports,
        common,
        write_output,
    )


def get_arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Confronta tre varianti di quantum walk con monete guidate "
            "sui miter ATPG."
        )
    )
    parser.add_argument(
        "benchmark",
        nargs="?",
        default="17",
        help="Numero circuito o percorso .bench (default: C17).",
    )
    parser.add_argument(
        "fault",
        nargs="?",
        type=int,
        help="Fault da analizzare, numerato da 1 (default: tutti).",
    )
    parser.add_argument(
        "--variant",
        choices=VARIANTS,
        help="Variante singola; se omessa esegue tutte e tre.",
    )
    parser.add_argument(
        "--max-walk-inputs",
        type=int,
        default=12,
        help="Limite ingressi per la simulazione esatta (default: 12).",
    )
    parser.add_argument(
        "--max-steps",
        type=int,
        default=100,
        help="Iterazioni massime per variante e baseline (default: 100).",
    )
    parser.add_argument(
        "--loop-weight",
        type=float,
        default=1.0,
        help="Peso del cappio lackadaisical (default: 1).",
    )
    parser.add_argument(
        "--walksat-trials",
        type=int,
        default=16,
        help="Numero di prove WalkSAT per fault (default: 16).",
    )
    parser.add_argument(
        "--walksat-noise",
        type=float,
        default=0.2,
        help="Rumore WalkSAT: probabilita' di scelta casuale (default: 0.2).",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=0,
        help="Seed riproducibile del baseline WalkSAT (default: 0).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=BLOCK_DIR / "risultati",
        help="Cartella per i JSON (default: blocco_3/risultati).",
    )
    args = parser.parse_args(argv)
    if args.fault is not None and args.fault < 1:
        parser.error("Il numero del fault deve essere maggiore o uguale a 1.")
    if args.max_walk_inputs < 1:
        parser.error("--max-walk-inputs deve essere positivo.")
    if args.max_steps < 0:
        parser.error("--max-steps deve essere non negativo.")
    if not math.isfinite(args.loop_weight) or args.loop_weight <= 0:
        parser.error("--loop-weight deve essere finito e positivo.")
    if args.walksat_trials < 1:
        parser.error("--walksat-trials deve essere positivo.")
    if not 0 <= args.walksat_noise <= 1:
        parser.error("--walksat-noise deve essere tra 0 e 1.")
    return args


def _comparison_report(
    benchmark: Path,
    total_faults: int | None,
    reports: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    names = tuple(reports)
    by_variant = {
        name: {
            fault["fault_number"]: fault
            for fault in report["faults"]
        }
        for name, report in reports.items()
    }
    fault_numbers = sorted(
        {
            number
            for variants in by_variant.values()
            for number in variants
        }
    )
    comparisons: list[dict[str, Any]] = []
    for fault_number in fault_numbers:
        rows = {
            name: by_variant[name].get(fault_number)
            for name in names
        }
        reference = next(
            (row for row in rows.values() if row is not None),
            None,
        )
        if reference is None or reference.get("status") != "analyzed":
            comparisons.append(
                {
                    "fault_number": fault_number,
                    "status": (
                        reference.get("status", "not_reported")
                        if reference
                        else "not_reported"
                    ),
                }
            )
            continue
        probabilities = {
            name: (
                rows[name].get("walk", {}).get(
                    "best_success_probability"
                )
                if rows[name]
                else None
            )
            for name in names
        }
        comparable = {
            name: value
            for name, value in probabilities.items()
            if isinstance(value, (int, float))
        }
        best_variant = (
            max(comparable, key=comparable.get)
            if comparable
            else None
        )
        comparisons.append(
            {
                "fault_number": fault_number,
                "status": "analyzed",
                "solution_count": reference["solution_count"],
                "best_quantum_variant": best_variant,
                "best_quantum_probability": (
                    comparable[best_variant] if best_variant else None
                ),
                "variant_best_probabilities": probabilities,
                "baseline_best_probabilities": {
                    baseline: reference.get("baselines", {})
                    .get(baseline, {})
                    .get("best_success_probability")
                    for baseline in ("skw", "grover")
                },
                "walksat_baseline": {
                    key: reference.get("baselines", {})
                    .get("walksat", {})
                    .get(key)
                    for key in (
                        "success_rate",
                        "mean_flips_to_solution",
                        "trials",
                        "max_flips_per_trial",
                    )
                },
                "best_iterations": {
                    name: (
                        rows[name].get("walk", {}).get("best_iteration")
                        if rows[name]
                        else None
                    )
                    for name in names
                },
            }
        )
    return {
        "format_version": 1,
        "block": 3,
        "report_type": "variant_comparison",
        "benchmark": str(benchmark),
        "total_faults": total_faults,
        "variants": list(names),
        "faults": comparisons,
        "interpretation": (
            "Le probabilita' massime sono confrontate nella stessa finestra "
            "di iterazioni; WalkSAT riporta tasso di successo e flip CNF, "
            "non probabilita' o iterazioni quantistiche."
        ),
    }


def main() -> None:
    args = get_arguments()
    benchmark = get_benchmark(args.benchmark)
    print(f"[Blocco 3] Benchmark: {benchmark}", flush=True)
    print(
        "[Blocco 3] Fase 1/3: caricamento miter ed enumerazione soluzioni...",
        flush=True,
    )
    total_faults, exports = load_fault_exports(benchmark, args.fault)

    print(
        f"[Blocco 3] Fase 2/3: baseline per {len(exports)} fault...",
        flush=True,
    )
    common = []
    for index, export in enumerate(exports, start=1):
        print(
            f"[Blocco 3] Baseline fault {export.fault_number} "
            f"({index}/{len(exports)})...",
            flush=True,
        )
        common.append(
            _base_fault_report(
                export,
                args.max_steps,
                args.max_walk_inputs,
                args.walksat_trials,
                args.walksat_noise,
                args.seed,
            )
        )
    selected = (
        [args.variant]
        if args.variant is not None
        else list(VARIANTS)
    )
    main_functions: dict[
        str,
        Callable[..., dict[str, Any]],
    ] = {
        "lackadaisical": main_lackadaisical,
        "static_weighted": main_static_weighted,
        "guided": main_guided,
    }
    reports: dict[str, dict[str, Any]] = {}
    for variant in selected:
        print(
            f"[Blocco 3] Fase 3/3: variante {variant} "
            f"({len(exports)} fault)...",
            flush=True,
        )
        reports[variant] = main_functions[variant](
            args,
            benchmark,
            total_faults,
            exports,
            common,
            write_output=True,
        )

    if args.variant is None:
        comparison = _comparison_report(
            benchmark,
            total_faults,
            reports,
        )
        comparison_path = _result_path(
            args,
            benchmark,
            "comparison",
        )
        _write_json(comparison, comparison_path)
        print()
        print("Confronto finale fra le tre varianti")
        print(f"JSON confronto: {comparison_path.resolve()}")
        print(
            f"{'Fault':>5} {'K':>5} {'Migliore variante':<20} "
            f"{'P migliore':>11} {'P SKW':>10} {'P Grover':>10} "
            f"{'WalkSAT':>9}"
        )
        print("-" * 88)
        for fault in comparison["faults"]:
            if fault["status"] != "analyzed":
                print(f"{fault['fault_number']:>5} {fault['status']}")
                continue
            baseline = fault["baseline_best_probabilities"]
            print(
                f"{fault['fault_number']:>5} "
                f"{fault['solution_count']:>5} "
                f"{str(fault['best_quantum_variant'] or 'N/D'):<20} "
                f"{_format_probability(fault['best_quantum_probability']):>11} "
                f"{_format_probability(baseline.get('skw')):>10} "
                f"{_format_probability(baseline.get('grover')):>10} "
                f"{_format_percentage(fault['walksat_baseline'].get('success_rate')):>9}"
            )


if __name__ == "__main__":
    main()
