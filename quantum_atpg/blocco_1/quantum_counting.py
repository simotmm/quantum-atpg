"""Quantum counting for a reversible fault miter.

The estimate is obtained with phase estimation on the ordinary Grover
iterate. A finite phase register gives a confidence bound, not a certificate
that the estimated number of marked inputs is correct.
"""

from __future__ import annotations

import math
from time import perf_counter
from typing import Optional

import numpy as np
from qiskit import QuantumCircuit
from qiskit.quantum_info import Statevector

from grover import _diffuser
from miter_oracle import (
    BooleanCircuit,
    append_miter_phase_oracle,
    required_miter_ancillas,
)


_PHASE_ESTIMATION_SUCCESS = 8 / math.pi**2


def _inverse_qft_matrix(n_qubits: int) -> np.ndarray:
    dimension = 1 << n_qubits
    indices = np.arange(dimension)
    qft = np.exp(
        2j * math.pi * np.outer(indices, indices) / dimension
    ) / math.sqrt(dimension)
    return qft.conjugate().T


def _counting_circuit(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    phase_qubits: int,
) -> QuantumCircuit:
    n_inputs = len(good.inputs)
    n_workspace = required_miter_ancillas(good, faulty)
    positions = list(range(phase_qubits, phase_qubits + n_inputs))
    workspace = list(
        range(phase_qubits + n_inputs, phase_qubits + n_inputs + n_workspace)
    )
    count_register = list(range(phase_qubits))
    circuit = QuantumCircuit(phase_qubits + n_inputs + n_workspace)

    for qubit in positions:
        circuit.h(qubit)
    for qubit in count_register:
        circuit.h(qubit)

    oracle = QuantumCircuit(n_inputs + n_workspace)
    append_miter_phase_oracle(
        oracle,
        good,
        faulty,
        input_qubits=range(n_inputs),
        workspace_qubits=range(n_inputs, n_inputs + n_workspace),
    )
    controlled_oracle = oracle.to_gate(label="controlled_miter_oracle").control()

    diffuser = QuantumCircuit(n_inputs)
    _diffuser(diffuser, range(n_inputs))
    # The circuit helper is -D (a harmless global phase for ordinary Grover),
    # but that phase is observable once the iterate is controlled in QPE.
    diffuser.global_phase = math.pi
    controlled_diffuser = diffuser.to_gate(label="controlled_diffuser").control()

    for index, control in enumerate(count_register):
        for _ in range(1 << index):
            circuit.append(
                controlled_oracle,
                [control, *positions, *workspace],
            )
            circuit.append(
                controlled_diffuser,
                [control, *positions],
            )

    circuit.unitary(
        _inverse_qft_matrix(phase_qubits),
        count_register,
        label="inverse_qft",
    )
    return circuit


def _single_count_candidate(
    measured_phase: int,
    phase_register_size: int,
    n_states: int,
) -> Optional[int]:
    """Return K only when its phase-error interval contains one integer."""

    phase = measured_phase / phase_register_size
    folded_phase = min(phase, 1 - phase)
    error = 1 / phase_register_size
    low_phase = max(0.0, folded_phase - error)
    high_phase = min(0.5, folded_phase + error)

    low_count = n_states * math.sin(math.pi * low_phase) ** 2
    high_count = n_states * math.sin(math.pi * high_phase) ** 2
    first_integer = max(0, math.ceil(low_count - 1e-12))
    last_integer = min(n_states, math.floor(high_count + 1e-12))
    if first_integer == last_integer:
        return first_integer
    return None


def run_quantum_counting(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    *,
    repetitions: int = 32,
    max_qubits: int = 22,
    max_oracle_queries: int = 10_000,
) -> dict[str, object]:
    """Estimate the number of miter solutions without enumerating inputs.

    The confidence bound applies to the selected modal estimate under ideal
    statevector simulation. ``estimated_solutions`` is never a proof of K.
    """

    if repetitions < 1:
        raise ValueError("repetitions deve essere positivo.")
    if max_qubits < 1 or max_oracle_queries < 1:
        raise ValueError("I limiti di risorse devono essere positivi.")

    n_inputs = len(good.inputs)
    n_states = 1 << n_inputs
    n_workspace = required_miter_ancillas(good, faulty)
    phase_qubits = max(
        1,
        math.ceil(math.log2(2 * math.pi * math.sqrt(n_states))) + 1,
    )
    n_qubits = phase_qubits + n_inputs + n_workspace
    phase_register_size = 1 << phase_qubits
    oracle_queries = repetitions * (phase_register_size - 1)

    base_result: dict[str, object] = {
        "estimated_solutions": None,
        "confidence_lower_bound": None,
        "phase_qubits": phase_qubits,
        "repetitions": repetitions,
        "oracle_queries": oracle_queries,
        "n_qubits": n_qubits,
        "gate_count": 0,
        "circuit_depth": 0,
        "total_circuit_depth": 0,
        "simulation_seconds": 0.0,
        "phase_estimates": [],
    }

    if n_qubits > max_qubits or oracle_queries > max_oracle_queries:
        return {
            **base_result,
            "status": "resource_limit",
            "warning": (
                "Quantum counting non eseguito: i limiti di qubit o query "
                "per la simulazione sono stati superati."
            ),
        }

    start = perf_counter()
    circuit = _counting_circuit(good, faulty, phase_qubits)
    state = Statevector.from_instruction(circuit)
    probabilities = state.probabilities()
    phase_mask = phase_register_size - 1
    phase_distribution = np.zeros(phase_register_size, dtype=float)
    for basis, probability in enumerate(probabilities):
        phase_distribution[basis & phase_mask] += probability

    candidates: list[int] = []
    phase_estimates: list[int] = []
    for _ in range(repetitions):
        phase = int(
            np.random.choice(
                phase_register_size,
                p=phase_distribution,
            )
        )
        phase_estimates.append(phase)
        candidate = _single_count_candidate(
            phase,
            phase_register_size,
            n_states,
        )
        if candidate is not None:
            candidates.append(candidate)

    elapsed = perf_counter() - start
    frequencies = {
        candidate: candidates.count(candidate)
        for candidate in set(candidates)
    }
    most_common = sorted(
        frequencies.items(),
        key=lambda item: (-item[1], item[0]),
    )
    estimated = None
    confidence = None
    status = "inconclusive"
    if most_common and most_common[0][1] > repetitions / 2:
        estimated = most_common[0][0]
        confidence = 1 - math.exp(
            -2
            * repetitions
            * (_PHASE_ESTIMATION_SUCCESS - 0.5) ** 2
        )
        status = "estimated"

    return {
        **base_result,
        "status": status,
        "estimated_solutions": estimated,
        "confidence_lower_bound": confidence,
        "gate_count": int(circuit.size()) * repetitions,
        "circuit_depth": int(circuit.depth()),
        "total_circuit_depth": int(circuit.depth()) * repetitions,
        "simulation_seconds": elapsed,
        "phase_estimates": phase_estimates,
        "warning": (
            "La stima di K ha confidenza finita e non certifica l'assenza "
            "di soluzioni."
            if status == "estimated"
            else "Quantum counting non ha isolato un singolo valore di K."
        ),
    }
