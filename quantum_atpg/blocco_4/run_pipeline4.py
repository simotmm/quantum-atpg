from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any


BLOCK_DIR = Path(__file__).resolve().parent
BLOCK_1_DIR = BLOCK_DIR.parent / "blocco_1"
BLOCK_2_DIR = BLOCK_DIR.parent / "blocco_2"
BLOCK_3_DIR = BLOCK_DIR.parent / "blocco_3"
for import_dir in (BLOCK_1_DIR, BLOCK_2_DIR, BLOCK_3_DIR):
    if str(import_dir) not in sys.path:
        sys.path.insert(0, str(import_dir))

from atpg_rust_bridge import RustMiter
from circuit_compilation import compile_fault_resources
from guided_walks import (
    guided_coin_states,
    lackadaisical_coin_state,
    simulate_coin_walk,
    static_scoap_coin,
)
from resource_estimation import (
    VARIANTS,
    classify_b54_outcomes,
    equal_t_budget_comparison,
    estimate_fault_resources,
)
from run_pipeline3 import (
    FaultExport,
    get_benchmark,
    load_fault_exports,
)
from skw_analysis import simulate_skw
from test_cube_analysis import analyze_solution_geometry, enumerate_test_cubes


def _assignment_string(assignment: int, n_variables: int) -> str:
    return "".join(
        str((assignment >> index) & 1)
        for index in range(n_variables)
    )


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


def _best_result(probabilities: list[float]) -> dict[str, Any]:
    best_iteration = max(
        range(len(probabilities)),
        key=probabilities.__getitem__,
    )
    return {
        "steps_simulated": len(probabilities) - 1,
        "best_iteration": best_iteration,
        "best_success_probability": probabilities[best_iteration],
    }


def _analyze_fault(
    export: FaultExport,
    max_steps: int,
    max_walk_inputs: int,
    max_compile_inputs: int,
    loop_weight: float,
    rotation_precision: float,
) -> dict[str, Any]:
    if export.miter is None:
        return {
            "fault_number": export.fault_number,
            "status": export.status,
            "reason": export.reason,
        }

    miter: RustMiter = export.miter
    if export.solution_assignments is None:
        raise RuntimeError(
            "Il fault non contiene il risultato dell'enumerazione "
            "quantistica necessario per verificare B.5.4."
        )

    assignments = export.solution_assignments
    n_variables = len(miter.good.inputs)
    print(
        f"[Blocco 4] Fault {export.fault_number}: analisi "
        f"(L={n_variables}, K={len(assignments)}).",
        flush=True,
    )
    print(
        f"[Blocco 4] Fault {export.fault_number}: analisi cubi e geometria...",
        flush=True,
    )
    cubes = enumerate_test_cubes(n_variables, assignments)
    geometry = analyze_solution_geometry(n_variables, assignments, cubes)
    grover = _grover_probabilities(
        n_variables,
        len(assignments),
        max_steps,
    )

    curves: dict[str, list[float]] = {"grover": grover}
    baselines: dict[str, Any] = {
        "grover": _best_result(grover),
    }
    coin_states_by_variant: dict[str, Any] = {}
    scoap_report: list[dict[str, Any]] | None = None
    guidance: dict[str, Any] | None = None
    if n_variables <= max(max_walk_inputs, max_compile_inputs):
        print(
            f"[Blocco 4] Fault {export.fault_number}: costruzione delle "
            "monete lackadaisical, SCOAP e guidata...",
            flush=True,
        )
        coin_states_by_variant["lackadaisical"] = (
            lackadaisical_coin_state(n_variables, loop_weight)
        )
        static_coin, scoap_report = static_scoap_coin(
            miter.good,
            miter.faulty,
        )
        coin_states_by_variant["static_weighted"] = static_coin
        guided_coins, guidance = guided_coin_states(
            miter.good,
            miter.faulty,
            n_variables,
            assignments,
        )
        coin_states_by_variant["guided"] = guided_coins

    if n_variables <= max_walk_inputs:
        print(
            f"[Blocco 4] Fault {export.fault_number}: simulazione SKW e "
            "delle varianti...",
            flush=True,
        )
        skw = simulate_skw(n_variables, assignments, max_steps)
        curves["skw"] = skw
        baselines["skw"] = _best_result(skw)

        curves["lackadaisical"] = simulate_coin_walk(
            n_variables,
            assignments,
            max_steps,
            coin_states_by_variant["lackadaisical"],
            loop_direction=True,
        )
        curves["static_weighted"] = simulate_coin_walk(
            n_variables,
            assignments,
            max_steps,
            static_coin,
        )
        curves["guided"] = simulate_coin_walk(
            n_variables,
            assignments,
            max_steps,
            coin_states_by_variant["guided"],
        )
        print(
            f"[Blocco 4] Fault {export.fault_number}: simulazioni completate.",
            flush=True,
        )

    if (
        n_variables <= max_compile_inputs
        and len(coin_states_by_variant) == len(VARIANTS)
    ):
        print(
            f"[Blocco 4] Fault {export.fault_number}: compilazione Qiskit "
            "per stima risorse...",
            flush=True,
        )
        resource_report = compile_fault_resources(
            miter.good,
            miter.faulty,
            coin_states_by_variant,
            rotation_precision,
        )
        resource_report["common"] = {
            "n_variables": n_variables,
            "n_outputs": len(miter.good.outputs),
            "good_gate_count": len(miter.good.gates),
            "faulty_gate_count": len(miter.faulty.gates),
            "rotation_precision": rotation_precision,
            "resource_method": "qiskit_transpilation",
        }
    else:
        print(
            f"[Blocco 4] Fault {export.fault_number}: stima analitica "
            "delle risorse...",
            flush=True,
        )
        resource_report = estimate_fault_resources(
            miter.good,
            miter.faulty,
            rotation_precision,
        )
        resource_report["common"]["resource_method"] = (
            "analytical_logical_estimate"
        )
    print(
        f"[Blocco 4] Fault {export.fault_number}: stima risorse completata "
        f"({resource_report['common']['resource_method']}).",
        flush=True,
    )

    print(
        f"[Blocco 4] Fault {export.fault_number}: confronto a pari T-count...",
        flush=True,
    )
    for variant in VARIANTS:
        if variant in curves:
            baselines[variant] = _best_result(curves[variant])

    resource_t_counts = {
        "grover": resource_report["baseline"]["grover"]["t_count_estimate"],
        "skw": resource_report["baseline"]["skw"]["t_count_estimate"],
        **{
            variant: resource_report["variants"][variant][
                "t_count_estimate"
            ]
            for variant in VARIANTS
        },
    }
    equal_cost = equal_t_budget_comparison(
        curves,
        resource_t_counts,
        max_steps,
    )
    print(
        f"[Blocco 4] Fault {export.fault_number}: confronto completato.",
        flush=True,
    )
    return {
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
        "test_cube_count": len(cubes),
        "test_cubes": [
            cube.to_json(miter.good.inputs)
            for cube in cubes
        ],
        "geometry": geometry,
        "baselines": baselines,
        "scoap": scoap_report if n_variables <= max_walk_inputs else None,
        "guidance": guidance if n_variables <= max_walk_inputs else None,
        "simulation_status": (
            "simulated"
            if n_variables <= max_walk_inputs
            else "walk_input_limit"
        ),
        "resource_method": resource_report["common"]["resource_method"],
        "resource_t_counts_per_step": resource_t_counts,
        "equal_t_budget_comparison": equal_cost,
        "resources": resource_report,
    }


def _result_path(
    args: argparse.Namespace,
    benchmark: Path,
) -> Path:
    suffix = f"_fault{args.fault}" if args.fault is not None else "_all"
    return args.output_dir / f"{benchmark.stem}{suffix}_blocco4.json"


def _write_json(report: dict[str, Any], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as output_file:
        json.dump(report, output_file, indent=2, ensure_ascii=False)
        output_file.write("\n")
    return path.resolve()


def _outcome_label(status: str) -> str:
    labels = {
        "achieved": "RAGGIUNTO",
        "incomplete": "INCOMPLETO",
        "not_observed": "NON OSSERVATO",
        "not_verifiable": "NON VERIFICABILE",
        "negative": "NEGATIVO (SKW sotto Grover)",
        "mixed": "MISTO",
        "tie": "PARITA'",
    }
    return labels.get(status, status.upper())


def print_summary(
    report: dict[str, Any],
    output_path: Path,
) -> None:
    outcomes = report["b54_outcomes"]
    minimum = outcomes["minimum_outcome"]
    positive = outcomes["positive_outcome"]
    print("\n" + "=" * 132)
    print("BLOCCO 4 - STIMA DELLE RISORSE E VERIFICA DEGLI ESITI B.5.4")
    print("=" * 132)
    print(f"Benchmark: {report['benchmark']}")
    print(
        f"Fault riportati: {report['faults_reported']} | "
        f"analizzati: {report['faults_analyzed']} | "
        f"totali Rust: {report['total_faults']}"
    )
    print(
        f"{'Fault':>5} {'L':>3} {'K':>4} {'Cubi':>5} "
        f"{'Q Grover':>9} {'T Grover':>10} "
        f"{'T Lack':>10} {'T Stat.':>10} {'T Guid.':>10} "
        f"{'P guid. (T)':>12}"
    )
    print("-" * 132)
    for fault in report["faults"]:
        if fault.get("status") != "analyzed":
            print(
                f"{fault.get('fault_number', '-'):>5} "
                f"{fault.get('status', 'unknown')}"
            )
            continue
        resources = fault["resources"]
        grover = resources["baseline"]["grover"]
        variant_costs = resources["variants"]
        guided_probability = fault["equal_t_budget_comparison"][
            "by_algorithm"
        ].get("guided", {}).get("best_success_probability")
        print(
            f"{fault['fault_number']:>5} "
            f"{fault['n_variables']:>3} "
            f"{fault['solution_count']:>4} "
            f"{fault['test_cube_count']:>5} "
            f"{grover['qubits']:>9} "
            f"{grover['t_count_estimate']:>10} "
            f"{variant_costs['lackadaisical']['t_count_estimate']:>10} "
            f"{variant_costs['static_weighted']['t_count_estimate']:>10} "
            f"{variant_costs['guided']['t_count_estimate']:>10} "
            f"{guided_probability if guided_probability is not None else 'N/D':>12}"
        )
    analyzed_faults = [
        fault
        for fault in report["faults"]
        if fault.get("status") == "analyzed"
    ]
    if analyzed_faults:
        algorithms = {
            "Grover": lambda fault: fault["resources"]["baseline"]["grover"],
            "SKW": lambda fault: fault["resources"]["baseline"]["skw"],
            "Lackadaisical": lambda fault: fault["resources"]["variants"][
                "lackadaisical"
            ],
            "Statica SCOAP": lambda fault: fault["resources"]["variants"][
                "static_weighted"
            ],
            "Guidata": lambda fault: fault["resources"]["variants"]["guided"],
        }
        print("\nMedie per iterazione sui fault analizzati")
        print(
            f"{'Algoritmo':<18} {'Qubit':>9} {'Porte':>12} "
            f"{'T-count':>12} {'Profondita':>12}"
        )
        print("-" * 68)
        for algorithm, selector in algorithms.items():
            samples = [selector(fault) for fault in analyzed_faults]
            averages = {
                key: sum(sample[key] for sample in samples) / len(samples)
                for key in (
                    "qubits",
                    "logical_gate_count",
                    "t_count_estimate",
                    "serial_depth_upper_bound",
                )
            }
            print(
                f"{algorithm:<18} "
                f"{averages['qubits']:>9.1f} "
                f"{averages['logical_gate_count']:>12.1f} "
                f"{averages['t_count_estimate']:>12.1f} "
                f"{averages['serial_depth_upper_bound']:>12.1f}"
            )
    print("\nESITO MINIMO (Blocchi 1, 2 e 4):")
    print(f"  {_outcome_label(minimum['status'])}")
    print(
        "  Copertura: "
        f"{minimum['faults_analyzed']}/{minimum['total_faults']} fault; "
        f"stime per tutte le monete: "
        f"{'si' if minimum['all_variants_estimated'] else 'no'}."
    )
    baseline = minimum["equal_t_budget_baseline"]
    print(
        "  Baseline SKW vs Grover a pari T-count: "
        f"{_outcome_label(baseline['status'])}; "
        f"SKW inferiore su {baseline['skw_below_grover']}, "
        f"superiore su {baseline['skw_above_grover']}, "
        f"pari su {baseline['ties']} fault confrontabili."
    )
    print(
        "\nESITO POSITIVO (varianti di moneta del Blocco 3 vs SKW "
        "a pari T-count):"
    )
    print(f"  {_outcome_label(positive['status'])}")
    for variant in VARIANTS:
        winners = positive["fault_numbers_improving_over_skw"][variant]
        print(
            f"  {variant}: miglioramento sullo SKW in "
            f"{len(winners)}/{positive['comparable_faults']} fault "
            f"{winners if winners else '(nessuno)'}."
        )
    guided_winners = positive["fault_numbers_improving_over_skw"]["guided"]
    print(
        "  Esito della moneta specificamente guidata dai mismatch: "
        f"{'POSITIVO' if guided_winners else 'NON OSSERVATO'}."
    )
    print(
        "  Miglioramenti misurati su Grover: "
        f"{positive['fault_numbers_improving_over_grover']}."
    )
    if positive["variants_beating_grover_on_multiple_faults"]:
        print(
            "  Varianti che superano Grover su almeno due fault: "
            f"{positive['variants_beating_grover_on_multiple_faults']}."
        )
    else:
        print("  Nessuna variante supera Grover su piu' fault.")
    print(f"\nReport JSON: {output_path}")
    print("=" * 132)


def get_arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Stima qubit, porte, T-count e profondita' per Grover e per le "
            "tre monete del Blocco 3; verifica gli esiti B.5.4."
        )
    )
    parser.add_argument(
        "benchmark",
        nargs="?",
        default="17",
        help="Numero ISCAS o percorso .bench (default: C17).",
    )
    parser.add_argument(
        "fault",
        nargs="?",
        type=int,
        help="Fault da analizzare, numerato da 1 (default: tutti).",
    )
    parser.add_argument(
        "--max-walk-inputs",
        type=int,
        default=12,
        help="Limite ingressi per simulare i walk (default: 12).",
    )
    parser.add_argument(
        "--max-steps",
        type=int,
        default=100,
        help="Budget di riferimento in iterazioni Grover (default: 100).",
    )
    parser.add_argument(
        "--max-compile-inputs",
        type=int,
        default=6,
        help=(
            "Massimo numero di ingressi per compilare i circuiti Qiskit "
            "(default: 6); oltre la soglia usa stime logiche."
        ),
    )
    parser.add_argument(
        "--loop-weight",
        type=float,
        default=1.0,
        help="Peso del loop lackadaisical (default: 1).",
    )
    parser.add_argument(
        "--rotation-precision",
        type=float,
        default=1e-8,
        help=(
            "Precisione usata dal modello asintotico di sintesi T delle "
            "rotazioni (default: 1e-8)."
        ),
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=BLOCK_DIR / "risultati",
        help="Cartella JSON (default: blocco_4/risultati).",
    )
    args = parser.parse_args(argv)
    if args.fault is not None and args.fault < 1:
        parser.error("Il numero del fault deve essere maggiore o uguale a 1.")
    if args.max_walk_inputs < 1:
        parser.error("--max-walk-inputs deve essere positivo.")
    if args.max_steps < 0:
        parser.error("--max-steps deve essere non negativo.")
    if args.max_compile_inputs < 1:
        parser.error("--max-compile-inputs deve essere positivo.")
    if not math.isfinite(args.loop_weight) or args.loop_weight <= 0:
        parser.error("--loop-weight deve essere finito e positivo.")
    if not math.isfinite(args.rotation_precision) or not (
        0 < args.rotation_precision < 1
    ):
        parser.error("--rotation-precision deve essere tra 0 e 1.")
    return args


def main(argv: list[str] | None = None) -> dict[str, Any]:
    args = get_arguments(argv)
    benchmark = get_benchmark(args.benchmark)
    print(f"[Blocco 4] Benchmark: {benchmark}", flush=True)
    print(
        "[Blocco 4] Caricamento fault ed enumerazione delle soluzioni...",
        flush=True,
    )
    total_faults, exports = load_fault_exports(benchmark, args.fault)

    print(
        f"[Blocco 4] Analisi dettagliata di {len(exports)} fault...",
        flush=True,
    )
    faults = []
    for index, export in enumerate(exports, start=1):
        print(
            f"[Blocco 4] Avanzamento fault "
            f"{export.fault_number} ({index}/{len(exports)}).",
            flush=True,
        )
        faults.append(
            _analyze_fault(
                export,
                args.max_steps,
                args.max_walk_inputs,
                args.max_compile_inputs,
                args.loop_weight,
                args.rotation_precision,
            )
        )
    analyzed = sum(fault.get("status") == "analyzed" for fault in faults)
    report: dict[str, Any] = {
        "format_version": 1,
        "block": 4,
        "benchmark": str(benchmark),
        "total_faults": total_faults,
        "faults_reported": len(faults),
        "faults_analyzed": analyzed,
        "configuration": {
            "max_walk_inputs": args.max_walk_inputs,
            "max_compile_inputs": args.max_compile_inputs,
            "max_steps": args.max_steps,
            "loop_weight": args.loop_weight,
            "rotation_precision": args.rotation_precision,
            "t_cost_metric": "estimated T-count",
        },
        "faults": faults,
    }
    report["b54_outcomes"] = classify_b54_outcomes(
        faults,
        total_faults,
    )

    output_path = _result_path(args, benchmark)
    print(
        f"[Blocco 4] Scrittura report JSON: {output_path}...",
        flush=True,
    )
    output_path = _write_json(report, output_path)
    print_summary(report, output_path)
    return report


if __name__ == "__main__":
    main()
