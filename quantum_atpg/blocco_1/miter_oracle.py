"""Reversible phase oracle for a fault-free/faulty Boolean-circuit miter.

The circuit descriptions are ordered, topological gate lists. Primary inputs
are shared between the two circuits; every gate output and miter temporary
uses a clean ancilla. Output tuples are paired by position.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Optional, Sequence, Tuple

import numpy as np
from qiskit import QuantumCircuit
from qiskit.quantum_info import Statevector


def _search_unknown_k(
    maximum_interval: int,
    sample: Callable[[int], int],
    verify: Callable[[int], Optional[int]],
) -> Tuple[int, int, int, int, int]:
    """Run the Boyer increasing-interval search until a candidate verifies."""

    interval = 1
    attempts = 0

    while True:
        iterations = int(np.random.randint(interval))
        sampled_assignment = sample(iterations)
        detected_assignment = verify(sampled_assignment)
        attempts += 1

        if detected_assignment is not None:
            return (
                iterations,
                sampled_assignment,
                detected_assignment,
                attempts,
                interval,
            )

        interval = min(maximum_interval, math.ceil(6 * interval / 5))


_UNARY_OPERATIONS = {"BUF", "NOT"}
_NARY_OPERATIONS = {"AND", "NAND", "OR", "NOR", "XOR", "XNOR"}
_CONSTANT_OPERATIONS = {"CONST0", "CONST1"}
_SUPPORTED_OPERATIONS = (
    _UNARY_OPERATIONS | _NARY_OPERATIONS | _CONSTANT_OPERATIONS
)


@dataclass(frozen=True)
class LogicGate:
    """A Boolean gate whose output is a fresh wire."""

    op: str
    inputs: Tuple[str, ...]
    output: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "op", self.op.strip().upper())
        object.__setattr__(self, "inputs", tuple(self.inputs))

        if self.op not in _SUPPORTED_OPERATIONS:
            raise ValueError(f"Operazione logica non supportata: {self.op!r}.")
        if not isinstance(self.output, str) or not self.output:
            raise ValueError("Il nome dell'uscita della porta deve essere una stringa non vuota.")

        if self.op in _UNARY_OPERATIONS and len(self.inputs) != 1:
            raise ValueError(f"{self.op} richiede esattamente un ingresso.")
        if self.op in _NARY_OPERATIONS and not self.inputs:
            raise ValueError(f"{self.op} richiede almeno un ingresso.")
        if self.op in _CONSTANT_OPERATIONS and self.inputs:
            raise ValueError(f"{self.op} non accetta ingressi.")

        if any(not isinstance(wire, str) or not wire for wire in self.inputs):
            raise ValueError("I nomi degli ingressi delle porte devono essere stringhe non vuote.")


@dataclass(frozen=True)
class BooleanCircuit:
    """A combinational Boolean circuit described in topological order."""

    inputs: Tuple[str, ...]
    gates: Tuple[LogicGate, ...]
    outputs: Tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "inputs", tuple(self.inputs))
        object.__setattr__(self, "gates", tuple(self.gates))
        object.__setattr__(self, "outputs", tuple(self.outputs))

        if not self.inputs:
            raise ValueError("Il circuito deve avere almeno un ingresso primario.")
        if not self.outputs:
            raise ValueError("Il circuito deve avere almeno un'uscita primaria.")
        if any(not isinstance(wire, str) or not wire for wire in self.inputs):
            raise ValueError("I nomi degli ingressi primari devono essere stringhe non vuote.")
        if len(set(self.inputs)) != len(self.inputs):
            raise ValueError("Gli ingressi primari devono avere nomi univoci.")

        available = set(self.inputs)
        for gate in self.gates:
            if gate.output in available:
                raise ValueError(f"Il filo {gate.output!r} è definito più di una volta.")
            missing = [wire for wire in gate.inputs if wire not in available]
            if missing:
                raise ValueError(
                    f"La porta {gate.output!r} usa ingressi non ancora definiti: {missing}."
                )
            available.add(gate.output)

        missing_outputs = [wire for wire in self.outputs if wire not in available]
        if missing_outputs:
            raise ValueError(f"Uscite non definite: {missing_outputs}.")


def required_miter_ancillas(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
) -> int:
    """Return clean ancillas needed by the reversible miter phase oracle."""

    _validate_miter(good, faulty)
    return len(good.gates) + len(faulty.gates) + len(good.outputs) + 1


def _validate_miter(good: BooleanCircuit, faulty: BooleanCircuit) -> None:
    if good.inputs != faulty.inputs:
        raise ValueError(
            "I circuiti fault-free e faulty devono condividere gli stessi ingressi "
            "primari nello stesso ordine."
        )
    if len(good.outputs) != len(faulty.outputs):
        raise ValueError(
            "I circuiti fault-free e faulty devono avere lo stesso numero di uscite."
        )


def validate_miter_solutions(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    solution_assignments: Sequence[int],
) -> list[int]:
    """Validate detection assignments supplied by the Rust ATPG simulator."""

    _validate_miter(good, faulty)
    n_states = 1 << len(good.inputs)
    validated = list(solution_assignments)
    if any(
        not isinstance(assignment, int)
        or isinstance(assignment, bool)
        or assignment < 0
        or assignment >= n_states
        for assignment in validated
    ):
        raise ValueError(
            f"Le assegnazioni di rilevamento devono essere interi tra 0 e {n_states - 1}."
        )
    if len(set(validated)) != len(validated):
        raise ValueError("Le assegnazioni di rilevamento devono essere univoche.")
    return validated


def evaluate_miter_output_mismatches(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    assignment: int,
) -> Tuple[bool, ...]:
    """Return the per-output good/faulty mismatch bits for one assignment."""

    _validate_miter(good, faulty)
    n_inputs = len(good.inputs)
    if (
        not isinstance(assignment, int)
        or isinstance(assignment, bool)
        or assignment < 0
        or assignment >= 1 << n_inputs
    ):
        raise ValueError(
            f"L'assegnamento deve essere un intero tra 0 e {(1 << n_inputs) - 1}."
        )

    def evaluate(circuit: BooleanCircuit) -> Tuple[int, ...]:
        values = {
            wire: (assignment >> bit) & 1
            for bit, wire in enumerate(circuit.inputs)
        }
        for gate in circuit.gates:
            inputs = [values[wire] for wire in gate.inputs]
            if gate.op == "CONST0":
                value = 0
            elif gate.op == "CONST1":
                value = 1
            elif gate.op == "BUF":
                value = inputs[0]
            elif gate.op == "NOT":
                value = 1 - inputs[0]
            elif gate.op == "AND":
                value = int(all(inputs))
            elif gate.op == "NAND":
                value = 1 - int(all(inputs))
            elif gate.op == "OR":
                value = int(any(inputs))
            elif gate.op == "NOR":
                value = 1 - int(any(inputs))
            elif gate.op == "XOR":
                value = sum(inputs) % 2
            elif gate.op == "XNOR":
                value = 1 - sum(inputs) % 2
            else:
                raise ValueError(
                    f"Operazione logica non supportata: {gate.op!r}."
                )
            values[gate.output] = value
        return tuple(values[wire] for wire in circuit.outputs)

    good_outputs = evaluate(good)
    faulty_outputs = evaluate(faulty)
    return tuple(
        good_value != faulty_value
        for good_value, faulty_value in zip(good_outputs, faulty_outputs)
    )


def evaluate_miter_assignment(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    assignment: int,
) -> bool:
    """Evaluate whether one input assignment detects the selected fault."""

    return any(
        evaluate_miter_output_mismatches(good, faulty, assignment)
    )


def sample_input_assignment(
    state: Statevector,
    n_inputs: int,
) -> int:
    """Sample the input register from a simulated quantum state."""

    if n_inputs < 1:
        raise ValueError("n_inputs deve essere positivo.")
    basis = int(
        np.random.choice(
            state.dim,
            p=state.probabilities(),
        )
    )
    return basis & ((1 << n_inputs) - 1)


def _append_compute_gate(
    qc: QuantumCircuit,
    gate: LogicGate,
    wires: dict[str, int],
    target: int,
) -> None:
    controls = [wires[wire] for wire in gate.inputs]
    op = gate.op

    if op == "CONST0":
        return
    if op == "CONST1":
        qc.x(target)
        return
    if op == "BUF":
        qc.cx(controls[0], target)
        return
    if op == "NOT":
        qc.x(target)
        qc.cx(controls[0], target)
        return

    if op in {"AND", "NAND", "OR", "NOR"}:
        # AND/OR are idempotent, so repeated fan-in wires need only one control.
        controls = list(dict.fromkeys(controls))

        if op in {"OR", "NOR"}:
            for control in controls:
                qc.x(control)

        if op in {"OR", "NAND"}:
            qc.x(target)

        qc.mcx(controls, target)

        if op in {"OR", "NOR"}:
            for control in reversed(controls):
                qc.x(control)
        return

    if op in {"XOR", "XNOR"}:
        # Repeated XOR inputs cancel in pairs.
        parity_controls = [
            control
            for control in dict.fromkeys(controls)
            if controls.count(control) % 2
        ]
        if op == "XNOR":
            qc.x(target)
        for control in parity_controls:
            qc.cx(control, target)
        return

    raise AssertionError(f"Operazione non gestita dopo la validazione: {op}")


def append_miter_phase_oracle(
    qc: QuantumCircuit,
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    input_qubits: Sequence[int],
    workspace_qubits: Sequence[int],
    coin_zero_controls: Sequence[int] = (),
) -> None:
    """Append the phase oracle ``(-1)^[C(x) != C_f(x)]`` and clean its work.

    ``input_qubits`` follow ``good.inputs`` order. ``workspace_qubits`` must be
    clean and have the size returned by :func:`required_miter_ancillas`.
    When ``coin_zero_controls`` is nonempty, the phase is applied only when all
    those qubits are zero, as required for the SKW marked coin.
    """

    _validate_miter(good, faulty)
    inputs = list(input_qubits)
    workspace = list(workspace_qubits)
    coin_controls = list(coin_zero_controls)

    if len(inputs) != len(good.inputs):
        raise ValueError(
            f"Attesi {len(good.inputs)} qubit di ingresso, ricevuti {len(inputs)}."
        )
    expected_workspace = required_miter_ancillas(good, faulty)
    if len(workspace) != expected_workspace:
        raise ValueError(
            f"Attese {expected_workspace} ancilla pulite, ricevute {len(workspace)}."
        )
    all_qubits = inputs + workspace + coin_controls
    if any(
        not isinstance(qubit, int) or isinstance(qubit, bool)
        or qubit < 0 or qubit >= qc.num_qubits
        for qubit in all_qubits
    ):
        raise ValueError("Tutti gli indici dei qubit devono esistere nel circuito.")
    if len(set(all_qubits)) != len(all_qubits):
        raise ValueError("Ingressi, workspace e controlli moneta devono essere disgiunti.")

    next_workspace = 0

    def allocate() -> int:
        nonlocal next_workspace
        qubit = workspace[next_workspace]
        next_workspace += 1
        return qubit

    def compute(circuit: BooleanCircuit) -> dict[str, int]:
        wire_qubits = dict(zip(circuit.inputs, inputs))
        for gate in circuit.gates:
            target = allocate()
            _append_compute_gate(qc, gate, wire_qubits, target)
            wire_qubits[gate.output] = target
        return wire_qubits

    good_wires = compute(good)
    faulty_wires = compute(faulty)

    differences = []
    for good_output, faulty_output in zip(good.outputs, faulty.outputs):
        difference = allocate()
        qc.cx(good_wires[good_output], difference)
        qc.cx(faulty_wires[faulty_output], difference)
        differences.append(difference)

    detection_flag = allocate()
    _append_compute_gate(
        qc,
        LogicGate("OR", tuple(f"diff_{i}" for i in range(len(differences))), "detected"),
        {f"diff_{i}": qubit for i, qubit in enumerate(differences)},
        detection_flag,
    )

    if coin_controls:
        for qubit in coin_controls:
            qc.x(qubit)
        qc.h(detection_flag)
        qc.mcx(coin_controls, detection_flag)
        qc.h(detection_flag)
        for qubit in reversed(coin_controls):
            qc.x(qubit)
    else:
        qc.z(detection_flag)

    _append_compute_gate(
        qc,
        LogicGate("OR", tuple(f"diff_{i}" for i in range(len(differences))), "detected"),
        {f"diff_{i}": qubit for i, qubit in enumerate(differences)},
        detection_flag,
    )
    for difference, good_output, faulty_output in reversed(
        list(zip(differences, good.outputs, faulty.outputs))
    ):
        qc.cx(faulty_wires[faulty_output], difference)
        qc.cx(good_wires[good_output], difference)

    for circuit, wire_qubits in ((faulty, faulty_wires), (good, good_wires)):
        for gate in reversed(circuit.gates):
            _append_compute_gate(qc, gate, wire_qubits, wire_qubits[gate.output])
