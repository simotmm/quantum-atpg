from __future__ import annotations

import math
from typing import Any

import numpy as np
from qiskit import QuantumCircuit, transpile
from qiskit.circuit import Gate
from qiskit.circuit.library import StatePreparation

from miter_oracle import (
    BooleanCircuit,
    LogicGate,
    _append_compute_gate,
    append_miter_phase_oracle,
    required_miter_ancillas,
)


_COMPILE_BASIS = [
    "h",
    "t",
    "tdg",
    "s",
    "sdg",
    "x",
    "z",
    "cx",
    "ry",
    "rz",
]


def _coin_reflection_gate(amplitudes: np.ndarray) -> Gate:
    coin_width = int(round(math.log2(len(amplitudes))))
    if 1 << coin_width != len(amplitudes):
        raise ValueError("Il vettore moneta deve avere dimensione potenza di due.")
    if coin_width == 0:
        circuit = QuantumCircuit(0)
        return circuit.to_gate(label="coin_reflection")

    preparation = StatePreparation(amplitudes)
    circuit = QuantumCircuit(coin_width)
    coin_qubits = list(range(coin_width))
    target = coin_qubits[-1]
    circuit.append(preparation.inverse(), coin_qubits)
    for qubit in coin_qubits:
        circuit.x(qubit)
    circuit.h(target)
    if coin_width == 1:
        circuit.x(target)
    else:
        circuit.mcx(coin_qubits[:-1], target)
    circuit.h(target)
    for qubit in reversed(coin_qubits):
        circuit.x(qubit)
    circuit.append(preparation, coin_qubits)
    return circuit.to_gate(label="coin_reflection")


def _append_miter_predicate(
    circuit: QuantumCircuit,
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    input_qubits: list[int],
    workspace: list[int],
) -> tuple[dict[str, int], dict[str, int], list[int], int]:
    cursor = 0

    def compute(boolean_circuit: BooleanCircuit) -> dict[str, int]:
        nonlocal cursor
        wires = dict(zip(boolean_circuit.inputs, input_qubits))
        for gate in boolean_circuit.gates:
            target = workspace[cursor]
            cursor += 1
            _append_compute_gate(circuit, gate, wires, target)
            wires[gate.output] = target
        return wires

    good_wires = compute(good)
    faulty_wires = compute(faulty)
    differences: list[int] = []
    for good_output, faulty_output in zip(good.outputs, faulty.outputs):
        difference = workspace[cursor]
        cursor += 1
        circuit.cx(good_wires[good_output], difference)
        circuit.cx(faulty_wires[faulty_output], difference)
        differences.append(difference)

    detected = workspace[cursor]
    cursor += 1
    _append_compute_gate(
        circuit,
        LogicGate(
            "OR",
            tuple(f"diff_{index}" for index in range(len(differences))),
            "detected",
        ),
        {
            f"diff_{index}": qubit
            for index, qubit in enumerate(differences)
        },
        detected,
    )
    if cursor != len(workspace):
        raise RuntimeError(
            "La valutazione reversibile del miter non ha consumato "
            "tutte le ancilla previste."
        )
    return good_wires, faulty_wires, differences, detected


def _uncompute_miter_predicate(
    circuit: QuantumCircuit,
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    good_wires: dict[str, int],
    faulty_wires: dict[str, int],
    differences: list[int],
    detected: int,
) -> None:
    _append_compute_gate(
        circuit,
        LogicGate(
            "OR",
            tuple(f"diff_{index}" for index in range(len(differences))),
            "detected",
        ),
        {
            f"diff_{index}": qubit
            for index, qubit in enumerate(differences)
        },
        detected,
    )
    for difference, good_output, faulty_output in reversed(
        list(zip(differences, good.outputs, faulty.outputs))
    ):
        circuit.cx(faulty_wires[faulty_output], difference)
        circuit.cx(good_wires[good_output], difference)
    for boolean_circuit, wires in ((faulty, faulty_wires), (good, good_wires)):
        for gate in reversed(boolean_circuit.gates):
            _append_compute_gate(
                circuit,
                gate,
                wires,
                wires[gate.output],
            )


def _append_coin_marking_and_reflection(
    circuit: QuantumCircuit,
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    input_qubits: list[int],
    coin_qubits: list[int],
    workspace: list[int],
    variant: str,
    coin_states: np.ndarray,
) -> None:
    good_wires, faulty_wires, differences, detected = _append_miter_predicate(
        circuit,
        good,
        faulty,
        input_qubits,
        workspace,
    )
    n_variables = len(input_qubits)
    coin_width = len(coin_qubits)

    if variant == "guided":
        for assignment in range(1 << n_variables):
            reflection = _coin_reflection_gate(coin_states[assignment])
            controlled = reflection.control(
                n_variables,
                ctrl_state=assignment,
            )
            circuit.append(controlled, [*input_qubits, *coin_qubits])
    else:
        reflection = _coin_reflection_gate(coin_states)
        circuit.append(reflection, coin_qubits)

    if variant == "guided":
        for assignment in range(1 << n_variables):
            reflection = _coin_reflection_gate(coin_states[assignment])
            controlled = reflection.control(
                n_variables + 1,
                ctrl_state=assignment | (1 << n_variables),
            )
            circuit.append(
                controlled,
                [*input_qubits, detected, *coin_qubits],
            )
    else:
        reflection = _coin_reflection_gate(coin_states)
        controlled = reflection.control(1)
        circuit.append(controlled, [detected, *coin_qubits])

    circuit.z(detected)
    _uncompute_miter_predicate(
        circuit,
        good,
        faulty,
        good_wires,
        faulty_wires,
        differences,
        detected,
    )


def _append_flip_flop_shift(
    circuit: QuantumCircuit,
    input_qubits: list[int],
    coin_qubits: list[int],
    n_directions: int,
) -> None:
    coin_width = len(coin_qubits)
    for direction in range(n_directions):
        if direction >= len(input_qubits):
            continue
        if coin_width == 0:
            circuit.x(input_qubits[direction])
            continue
        for bit, qubit in enumerate(coin_qubits):
            if not (direction >> bit) & 1:
                circuit.x(qubit)
        circuit.mcx(coin_qubits, input_qubits[direction])
        for bit, qubit in reversed(list(enumerate(coin_qubits))):
            if not (direction >> bit) & 1:
                circuit.x(qubit)


def _build_walk_step(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    variant: str,
    coin_states: np.ndarray,
    n_directions: int,
) -> QuantumCircuit:
    n_variables = len(good.inputs)
    coin_width = int(round(math.log2(coin_states.shape[-1])))
    workspace_count = required_miter_ancillas(good, faulty)
    circuit = QuantumCircuit(n_variables + coin_width + workspace_count)
    input_qubits = list(range(n_variables))
    coin_qubits = list(range(n_variables, n_variables + coin_width))
    workspace = list(
        range(n_variables + coin_width, circuit.num_qubits)
    )
    _append_coin_marking_and_reflection(
        circuit,
        good,
        faulty,
        input_qubits,
        coin_qubits,
        workspace,
        variant,
        coin_states,
    )
    _append_flip_flop_shift(
        circuit,
        input_qubits,
        coin_qubits,
        n_directions,
    )
    return circuit


def _build_grover_iteration(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
) -> QuantumCircuit:
    n_variables = len(good.inputs)
    workspace_count = required_miter_ancillas(good, faulty)
    circuit = QuantumCircuit(n_variables + workspace_count)
    input_qubits = list(range(n_variables))
    workspace = list(range(n_variables, circuit.num_qubits))
    append_miter_phase_oracle(
        circuit,
        good,
        faulty,
        input_qubits,
        workspace,
    )
    for qubit in input_qubits:
        circuit.h(qubit)
        circuit.x(qubit)
    target = input_qubits[-1]
    circuit.h(target)
    if n_variables == 1:
        circuit.x(target)
    else:
        circuit.mcx(input_qubits[:-1], target)
    circuit.h(target)
    for qubit in input_qubits:
        circuit.x(qubit)
        circuit.h(qubit)
    return circuit


def _build_skw_step(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
) -> QuantumCircuit:
    n_variables = len(good.inputs)
    coin_width = math.ceil(math.log2(n_variables)) if n_variables > 1 else 0
    amplitudes = np.zeros(1 << coin_width, dtype=float)
    amplitudes[:n_variables] = 1 / math.sqrt(n_variables)
    return _build_walk_step(
        good,
        faulty,
        "static_weighted",
        amplitudes,
        n_variables,
    )


def _compile_metrics(
    circuit: QuantumCircuit,
    rotation_precision: float,
) -> dict[str, Any]:
    compiled = transpile(
        circuit,
        basis_gates=_COMPILE_BASIS,
        optimization_level=0,
    )
    raw_counts = {
        str(name): int(count)
        for name, count in compiled.count_ops().items()
    }
    rotations = raw_counts.get("ry", 0) + raw_counts.get("rz", 0)
    rotation_t_per_gate = math.ceil(
        3 * math.log2(1 / rotation_precision)
    )
    exact_t_count = raw_counts.get("t", 0) + raw_counts.get("tdg", 0)
    rotation_t_estimate = rotations * rotation_t_per_gate
    return {
        "qubits": compiled.num_qubits,
        "logical_gate_count": compiled.size(),
        "gate_counts": raw_counts,
        "t_count_estimate": exact_t_count + rotation_t_estimate,
        "t_count_from_compiled_clifford_t_gates": exact_t_count,
        "t_count_from_rotation_synthesis_estimate": rotation_t_estimate,
        "t_depth_estimate": exact_t_count + rotation_t_estimate,
        "serial_depth_upper_bound": compiled.depth(),
        "extra_clean_ancillas_for_mcx": 0,
        "compiled_depth": compiled.depth(),
        "arbitrary_rotation_count": rotations,
    }


def compile_fault_resources(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    coin_states_by_variant: dict[str, np.ndarray],
    rotation_precision: float = 1e-8,
) -> dict[str, Any]:
    if not math.isfinite(rotation_precision) or not (
        0 < rotation_precision < 1
    ):
        raise ValueError("La precisione delle rotazioni deve essere tra 0 e 1.")

    n_variables = len(good.inputs)
    grover_metrics = _compile_metrics(
        _build_grover_iteration(good, faulty),
        rotation_precision,
    )
    skw_metrics = _compile_metrics(
        _build_skw_step(good, faulty),
        rotation_precision,
    )
    variants: dict[str, dict[str, Any]] = {}
    for variant, coin_states in coin_states_by_variant.items():
        if variant == "guided":
            n_directions = n_variables
            padded_states = np.zeros(
                (coin_states.shape[0], 1 << math.ceil(math.log2(n_directions))),
                dtype=float,
            )
            padded_states[:, :n_directions] = coin_states
        else:
            n_directions = (
                coin_states.shape[-1]
                if variant == "lackadaisical"
                else n_variables
            )
            coin_width = (
                math.ceil(math.log2(n_directions))
                if n_directions > 1
                else 0
            )
            padded_states = np.zeros(1 << coin_width, dtype=float)
            padded_states[:n_directions] = coin_states
        variants[variant] = _compile_metrics(
            _build_walk_step(
                good,
                faulty,
                variant,
                padded_states,
                n_directions,
            ),
            rotation_precision,
        )
        variants[variant]["coin_qubits"] = (
            int(round(math.log2(padded_states.shape[-1])))
            if padded_states.shape[-1] > 1
            else 0
        )
        variants[variant]["coin_directions"] = n_directions

    return {
        "model": (
            "Qiskit transpilation of one complete logical iteration/step "
            "to Clifford+T plus explicit RY/RZ rotation gates"
        ),
        "assumptions": {
            "basis_gates": _COMPILE_BASIS,
            "optimization_level": 0,
            "arbitrary_rotation_t_cost": (
                "ceil(3*log2(1/precision)) T per transpiled RY/RZ"
            ),
            "t_depth_estimate": (
                "serial upper bound: compiled T/TDG count plus estimated "
                "T cost of all RY/RZ rotations"
            ),
            "guided_coin": (
                "one controlled coin-reflection table entry per position "
                "and one miter-detection-controlled correction per position"
            ),
            "walk_marking": (
                "compute output mismatches and detection flag, apply the "
                "coin reflection, cancel it on marked positions, phase-mark, "
                "uncompute, then perform the flip-flop shift"
            ),
        },
        "baseline": {
            "grover": grover_metrics,
            "skw": skw_metrics,
        },
        "variants": variants,
    }
