from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from typing import Any

from miter_oracle import (
    BooleanCircuit,
    LogicGate,
    build_miter_cnf,
    required_miter_ancillas,
)


VARIANTS = ("lackadaisical", "static_weighted", "guided")


@dataclass
class _GateBudget:
    x: int = 0
    cx: int = 0
    ccx: int = 0
    h: int = 0
    z: int = 0
    rotations: int = 0
    multi_controlled_x_calls: int = 0
    max_clean_ancillas: int = 0

    def add_mcx(self, controls: int, count: int = 1) -> None:
        if controls < 0 or count < 0:
            raise ValueError("Controlli e molteplicità devono essere non negativi.")
        if count == 0:
            return
        self.multi_controlled_x_calls += count
        if controls == 0:
            self.x += count
        elif controls == 1:
            self.cx += count
        else:
            self.ccx += count * (2 * controls - 3)
            self.max_clean_ancillas = max(
                self.max_clean_ancillas,
                controls - 2,
            )

    def add_controlled_rotations(
        self,
        count: int,
        controls: int = 0,
    ) -> None:
        if count < 0 or controls < 0:
            raise ValueError("Rotazioni e controlli devono essere non negativi.")
        self.rotations += count * (1 + 2 * controls)
        self.cx += count * 2 * controls

    def to_json(
        self,
        base_qubits: int,
        rotation_precision: float,
    ) -> dict[str, Any]:
        if not math.isfinite(rotation_precision) or not (
            0 < rotation_precision < 1
        ):
            raise ValueError("La precisione delle rotazioni deve essere tra 0 e 1.")

        rotation_t_per_gate = math.ceil(
            3 * math.log2(1 / rotation_precision)
        )
        rotation_t_count = self.rotations * rotation_t_per_gate
        t_count = 7 * self.ccx + rotation_t_count
        serial_depth = (
            self.x
            + self.cx
            + self.ccx
            + self.h
            + self.z
            + self.rotations
        )
        return {
            "qubits": base_qubits + self.max_clean_ancillas,
            "logical_gate_count": (
                self.x
                + self.cx
                + self.ccx
                + self.h
                + self.z
                + self.rotations
            ),
            "gate_counts": {
                "X": self.x,
                "CX": self.cx,
                "CCX_equivalent": self.ccx,
                "H": self.h,
                "Z": self.z,
                "arbitrary_single_qubit_rotations": self.rotations,
                "MCX_calls_before_decomposition": (
                    self.multi_controlled_x_calls
                ),
            },
            "t_count_estimate": t_count,
            "t_count_from_toffoli_decomposition": 7 * self.ccx,
            "t_count_from_rotation_synthesis_estimate": rotation_t_count,
            "t_depth_estimate": 3 * self.ccx + rotation_t_count,
            "serial_depth_upper_bound": serial_depth,
            "extra_clean_ancillas_for_mcx": self.max_clean_ancillas,
        }


def _add_boolean_gate(budget: _GateBudget, gate: LogicGate) -> None:
    controls = [wire for wire, count in Counter(gate.inputs).items() if count]
    op = gate.op

    if op == "CONST0":
        return
    if op == "CONST1":
        budget.x += 1
        return
    if op == "BUF":
        budget.cx += 1
        return
    if op == "NOT":
        budget.x += 1
        budget.cx += 1
        return
    if op in ("AND", "NAND", "OR", "NOR"):
        if op in ("OR", "NOR"):
            budget.x += len(controls)
        if op in ("OR", "NAND"):
            budget.x += 1
        budget.add_mcx(len(controls))
        if op in ("OR", "NOR"):
            budget.x += len(controls)
        return
    if op in ("XOR", "XNOR"):
        parity_controls = [
            wire
            for wire, count in Counter(gate.inputs).items()
            if count % 2
        ]
        budget.cx += len(parity_controls)
        if op == "XNOR":
            budget.x += 1
        return
    raise ValueError(f"Operazione logica non supportata: {op!r}.")


def _add_miter_phase_oracle(
    budget: _GateBudget,
    good: BooleanCircuit,
    faulty: BooleanCircuit,
) -> None:
    cnf = build_miter_cnf(good, faulty)
    for gate in cnf.computation_gates:
        _add_boolean_gate(budget, gate)
    detection_symbols = tuple(
        cnf.variable_symbols[variable_id - 1]
        for variable_id in cnf.detection_clause
    )
    detection_gate = LogicGate("OR", detection_symbols, "cnf_detected")
    _add_boolean_gate(budget, detection_gate)
    budget.z += 1
    _add_boolean_gate(budget, detection_gate)
    for gate in reversed(cnf.computation_gates):
        _add_boolean_gate(budget, gate)


def _add_mcz(
    budget: _GateBudget,
    controls: int,
    zero_controls: int,
) -> None:
    if controls < 1:
        budget.z += 1
        return
    budget.x += 2 * zero_controls
    budget.h += 2
    budget.add_mcx(controls - 1)


def _add_coin_reflection(
    budget: _GateBudget,
    coin_width: int,
    preparation_rotations: int,
    selector_controls: int = 0,
    selector_zero_controls: int = 0,
    repetitions: int = 1,
) -> None:
    if coin_width == 0 or repetitions == 0:
        return

    budget.add_controlled_rotations(
        2 * preparation_rotations * repetitions,
        selector_controls + coin_width - 1,
    )
    budget.x += 2 * (coin_width - 1) * repetitions
    budget.h += 2 * repetitions
    budget.add_mcx(
        coin_width + selector_controls - 1,
        count=repetitions,
    )
    budget.x += 2 * selector_zero_controls * repetitions


def _add_walk_shift(
    budget: _GateBudget,
    n_variables: int,
    coin_width: int,
) -> None:
    for _ in range(n_variables):
        budget.x += 2 * coin_width
        budget.add_mcx(coin_width)


def _coin_width(n_directions: int) -> int:
    return math.ceil(math.log2(n_directions)) if n_directions > 1 else 0


def _oracle_budget(good: BooleanCircuit, faulty: BooleanCircuit) -> _GateBudget:
    budget = _GateBudget()
    _add_miter_phase_oracle(budget, good, faulty)
    return budget


def _skw_budget(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    n_variables: int,
) -> tuple[_GateBudget, int]:
    budget = _oracle_budget(good, faulty)
    coin_width = _coin_width(n_variables)
    if coin_width:
        budget.h += 2 * coin_width
        _add_mcz(
            budget,
            controls=coin_width,
            zero_controls=coin_width,
        )
    _add_walk_shift(budget, n_variables, coin_width)
    return budget, coin_width


def _grover_budget(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    n_variables: int,
) -> _GateBudget:
    budget = _oracle_budget(good, faulty)
    budget.h += 2 * n_variables
    budget.x += 2 * n_variables
    _add_mcz(
        budget,
        controls=n_variables,
        zero_controls=n_variables,
    )
    return budget


def _walk_budget(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    n_variables: int,
    variant: str,
) -> tuple[_GateBudget, int, int]:
    budget = _oracle_budget(good, faulty)
    n_directions = n_variables + int(variant == "lackadaisical")
    coin_width = _coin_width(n_directions)
    preparation_rotations = (1 << coin_width) - 1

    if variant == "guided":
        positions = 1 << n_variables
        _add_coin_reflection(
            budget,
            coin_width,
            preparation_rotations,
            selector_controls=n_variables,
            selector_zero_controls=n_variables,
            repetitions=positions,
        )
        _add_coin_reflection(
            budget,
            coin_width,
            preparation_rotations,
            selector_controls=n_variables + 1,
            selector_zero_controls=n_variables,
            repetitions=positions,
        )
    else:
        _add_coin_reflection(
            budget,
            coin_width,
            preparation_rotations,
        )
        _add_coin_reflection(
            budget,
            coin_width,
            preparation_rotations,
            selector_controls=1,
        )

    _add_walk_shift(budget, n_variables, coin_width)
    return budget, coin_width, n_directions


def estimate_fault_resources(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    rotation_precision: float = 1e-8,
) -> dict[str, Any]:
    if good.inputs != faulty.inputs:
        raise ValueError("I circuiti del miter devono condividere gli ingressi.")
    if not math.isfinite(rotation_precision) or not (
        0 < rotation_precision < 1
    ):
        raise ValueError("La precisione delle rotazioni deve essere tra 0 e 1.")

    n_variables = len(good.inputs)
    workspace_qubits = required_miter_ancillas(good, faulty)
    common = {
        "n_variables": n_variables,
        "n_outputs": len(good.outputs),
        "good_gate_count": len(good.gates),
        "faulty_gate_count": len(faulty.gates),
        "miter_workspace_qubits": workspace_qubits,
        "rotation_precision": rotation_precision,
    }

    grover = _grover_budget(good, faulty, n_variables)
    grover_qubits = n_variables + workspace_qubits
    skw, skw_coin_width = _skw_budget(good, faulty, n_variables)
    baseline = {
        "grover": grover.to_json(grover_qubits, rotation_precision),
        "skw": {
            **skw.to_json(
                n_variables + workspace_qubits + skw_coin_width,
                rotation_precision,
            ),
            "coin_qubits": skw_coin_width,
        },
    }
    walk_resources: dict[str, dict[str, Any]] = {}

    for variant in VARIANTS:
        budget, coin_width, directions = _walk_budget(
            good,
            faulty,
            n_variables,
            variant,
        )
        base_qubits = n_variables + workspace_qubits + coin_width
        walk_resources[variant] = {
            **budget.to_json(base_qubits, rotation_precision),
            "coin_qubits": coin_width,
            "coin_directions": directions,
        }

    return {
        "model": (
            "Tseitin miter CNF projected onto primary inputs plus logical X/CX/CCX, "
            "state-preparation rotation, and flip-flop shift estimates"
        ),
        "assumptions": {
            "toffoli_decomposition_t_count": 7,
            "toffoli_decomposition_t_depth": 3,
            "multi_controlled_x_decomposition": (
                "2k-3 CCX and k-2 reusable clean ancillas for k>=2; "
                "X/CX for 0/1 controls"
            ),
            "rotation_synthesis": (
                "ceil(3*log2(1/precision)) T per elementary RY; controlled "
                "RY counted as 1+2*controls elementary rotations and "
                "2*controls CX"
            ),
            "depth": "serial logical upper bound; not hardware-scheduled",
            "guided_coin": (
                "position-controlled table of 2^L coin reflections, plus "
                "one marked-position correction per table row"
            ),
            "state_preparation": (
                "2^c-1 real rotations; each is conservatively counted with "
                "up to c-1 internal controls"
            ),
            "miter_oracle": (
                "CNF auxiliary variables are reversibly computed from primary "
                "inputs; mark the output-difference clause and uncompute"
            ),
        },
        "common": common,
        "baseline": baseline,
        "variants": walk_resources,
    }


def equal_t_budget_comparison(
    probabilities: dict[str, list[float]],
    t_counts: dict[str, int],
    max_reference_steps: int,
) -> dict[str, Any]:
    if max_reference_steps < 0:
        raise ValueError("max_reference_steps deve essere non negativo.")
    if "grover" not in probabilities or "grover" not in t_counts:
        raise ValueError("Il confronto richiede la baseline Grover.")
    if any(value < 0 for value in t_counts.values()):
        raise ValueError("I T-count per passo non possono essere negativi.")

    reference_t_count = t_counts["grover"]
    if reference_t_count == 0:
        return {
            "status": "unavailable_zero_grover_t_count",
            "budget_t_count": 0,
            "reference_steps": max_reference_steps,
            "by_algorithm": {},
        }

    budget = max_reference_steps * reference_t_count
    result: dict[str, Any] = {
        "budget_t_count": budget,
        "reference_steps": max_reference_steps,
        "by_algorithm": {},
    }
    for name, curve in probabilities.items():
        if not curve:
            continue
        algorithm_t_count = t_counts[name]
        affordable_steps = (
            len(curve) - 1
            if algorithm_t_count == 0
            else min(
                len(curve) - 1,
                budget // algorithm_t_count,
            )
        )
        best_probability = max(curve[: affordable_steps + 1])
        result["by_algorithm"][name] = {
            "steps_within_budget": affordable_steps,
            "best_success_probability": best_probability,
        }
    return result


def classify_b54_outcomes(
    fault_results: list[dict[str, Any]],
    total_faults: int | None,
    required_variants: tuple[str, ...] = VARIANTS,
) -> dict[str, Any]:
    analyzed = [
        fault
        for fault in fault_results
        if fault.get("status") == "analyzed"
    ]
    complete_variants = bool(analyzed) and all(
        all(
            variant in fault.get("resources", {}).get("variants", {})
            for variant in required_variants
        )
        for fault in analyzed
    )
    fault_coverage_complete = (
        total_faults is not None
        and len(fault_results) == total_faults
        and all(
            fault.get("status")
            in ("analyzed", "not_observable_at_primary_outputs")
            for fault in fault_results
        )
    )
    minimum_achieved = (
        bool(analyzed)
        and complete_variants
        and fault_coverage_complete
        and all(
            "test_cube_count" in fault
            and "equal_t_budget_comparison" in fault
            and "skw"
            in fault["equal_t_budget_comparison"]["by_algorithm"]
            for fault in analyzed
        )
    )

    variant_wins: Counter[str] = Counter()
    grover_wins: Counter[str] = Counter()
    variant_win_faults: dict[str, list[int]] = {
        variant: [] for variant in required_variants
    }
    grover_win_faults: dict[str, list[int]] = {
        variant: [] for variant in required_variants
    }
    skw_below_grover = 0
    skw_above_grover = 0
    comparable_faults = 0
    for fault in analyzed:
        comparison = fault.get("equal_t_budget_comparison", {}).get(
            "by_algorithm",
            {},
        )
        skw = comparison.get("skw", {}).get("best_success_probability")
        if not isinstance(skw, (int, float)):
            continue
        grover = comparison.get("grover", {}).get(
            "best_success_probability"
        )
        if not isinstance(grover, (int, float)):
            continue
        comparable_faults += 1
        if skw < grover - 1e-9:
            skw_below_grover += 1
        elif skw > grover + 1e-9:
            skw_above_grover += 1
        for variant in required_variants:
            score = comparison.get(variant, {}).get(
                "best_success_probability"
            )
            if isinstance(score, (int, float)) and score > skw + 1e-9:
                variant_wins[variant] += 1
                variant_win_faults[variant].append(fault["fault_number"])
            if (
                isinstance(score, (int, float))
                and isinstance(grover, (int, float))
                and score > grover + 1e-9
            ):
                grover_wins[variant] += 1
                grover_win_faults[variant].append(fault["fault_number"])

    positive_fault_count = sum(variant_wins.values())
    positive_achieved = positive_fault_count > 0
    if comparable_faults == 0:
        positive_status = "not_verifiable"
    else:
        positive_status = "achieved" if positive_achieved else "not_observed"
    if comparable_faults == 0:
        baseline_status = "not_verifiable"
    elif skw_above_grover:
        baseline_status = "mixed"
    elif skw_below_grover:
        baseline_status = "negative"
    else:
        baseline_status = "tie"
    grover_class_wins = {
        variant: count
        for variant, count in grover_wins.items()
        if count >= 2
    }
    return {
        "minimum_outcome": {
            "status": "achieved" if minimum_achieved else "incomplete",
            "criteria": (
                "Rust miter coverage plus test-cube/SKW/Grover baseline "
                "and resource estimates for all three variants on every "
                "reported fault"
            ),
            "faults_reported": len(fault_results),
            "faults_analyzed": len(analyzed),
            "total_faults": total_faults,
            "all_variants_estimated": complete_variants,
            "fault_coverage_complete": fault_coverage_complete,
            "equal_t_budget_baseline": {
                "status": baseline_status,
                "comparable_faults": comparable_faults,
                "skw_below_grover": skw_below_grover,
                "skw_above_grover": skw_above_grover,
                "ties": (
                    comparable_faults
                    - skw_below_grover
                    - skw_above_grover
                ),
            },
        },
        "positive_outcome": {
            "status": positive_status,
            "constraint_guided_variant_status": (
                "not_verifiable"
                if comparable_faults == 0
                else (
                    "achieved"
                    if variant_win_faults.get("guided")
                    else "not_observed"
                )
            ),
            "criteria": (
                "at least one variant exceeds SKW success probability by "
                "more than 1e-9 on at least one fault at equal T-count budget"
            ),
            "fault_variant_improvements_over_skw": dict(variant_wins),
            "fault_numbers_improving_over_skw": variant_win_faults,
            "fault_variant_improvements_over_grover": dict(grover_wins),
            "fault_numbers_improving_over_grover": grover_win_faults,
            "comparable_faults": comparable_faults,
            "variants_beating_grover_on_multiple_faults": grover_class_wins,
            "interpretation": (
                "Grover superiority on multiple faults is reported separately "
                "as evidence beyond the minimum positive criterion."
            ),
        },
    }
