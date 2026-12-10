"""Reversible phase oracle for a fault-free/faulty Boolean-circuit miter.

The circuit descriptions are ordered, topological gate lists. Primary inputs
are shared between the two circuits; every gate output and miter temporary
uses a clean ancilla. Output tuples are paired by position.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache
from typing import Callable, Optional, Sequence, Tuple

import numpy as np
from qiskit import QuantumCircuit
from qiskit_aer import AerSimulator
from qiskit.quantum_info import Statevector


_BOYER_GROWTH_FACTOR = 6 / 5
_BOYER_FINAL_ATTEMPTS = 10


def _boyer_attempt_budget(maximum_interval: int) -> int:
    """Allow ten trials at the maximum Boyer interval after the ramp-up."""

    ramp_attempts = math.ceil(
        math.log(maximum_interval) / math.log(_BOYER_GROWTH_FACTOR)
    )
    return ramp_attempts + _BOYER_FINAL_ATTEMPTS


def _search_unknown_k(
    maximum_interval: int,
    sample: Callable[[int], int],
    verify: Callable[[int], Optional[int]],
    maximum_attempts: int,
) -> Tuple[int, int, Optional[int], int, int]:
    """Run bounded Boyer search; return no detected assignment on exhaustion."""

    if maximum_attempts < 1:
        raise ValueError("maximum_attempts deve essere positivo.")

    interval = 1
    attempts = 0
    sampled_iteration = 0
    sampled_assignment = 0

    while attempts < maximum_attempts:
        sampled_iteration = int(np.random.randint(interval))
        sampled_assignment = sample(sampled_iteration)
        detected_assignment = verify(sampled_assignment)
        attempts += 1

        if detected_assignment is not None:
            return (
                sampled_iteration,
                sampled_assignment,
                detected_assignment,
                attempts,
                interval,
            )

        if attempts < maximum_attempts:
            interval = min(
                maximum_interval,
                math.ceil(_BOYER_GROWTH_FACTOR * interval),
            )

    return (
        sampled_iteration,
        sampled_assignment,
        None,
        attempts,
        interval,
    )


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


@dataclass(frozen=True)
class MiterCNF:
    """Tseitin CNF for the good/faulty output-difference predicate."""

    input_symbols: Tuple[str, ...]
    variable_symbols: Tuple[str, ...]
    clauses: Tuple[Tuple[int, ...], ...]
    computation_gates: Tuple[LogicGate, ...]
    detection_clause: Tuple[int, ...]


@lru_cache(maxsize=256)
def build_miter_cnf(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
) -> MiterCNF:
    """Build a Tseitin CNF whose satisfying inputs detect the selected fault.

    Internal variables have a unique value for each primary-input assignment.
    They are computed as oracle work bits and are not part of the search space.
    """

    _validate_miter(good, faulty)
    input_symbols = tuple(f"input_{index}" for index in range(len(good.inputs)))
    variable_symbols = list(input_symbols)
    variable_ids = {
        symbol: index + 1
        for index, symbol in enumerate(input_symbols)
    }
    computation_gates = []
    clauses = []
    auxiliary_index = 0

    def new_variable(symbol: str) -> int:
        if symbol in variable_ids:
            raise ValueError(f"Variabile CNF duplicata: {symbol!r}.")
        variable_id = len(variable_symbols) + 1
        variable_symbols.append(symbol)
        variable_ids[symbol] = variable_id
        return variable_id

    def new_auxiliary_symbol() -> str:
        nonlocal auxiliary_index
        auxiliary_index += 1
        return f"xor_aux_{auxiliary_index}"

    def add_gate(op: str, inputs: Tuple[str, ...], output: str) -> None:
        output_id = variable_ids.get(output)
        if output_id is None:
            output_id = new_variable(output)
        input_ids = tuple(variable_ids[symbol] for symbol in inputs)

        if op in {"XOR", "XNOR"} and len(inputs) > 2:
            accumulator = inputs[0]
            for index, input_symbol in enumerate(inputs[1:]):
                is_final = index == len(inputs) - 2
                target_symbol = output if is_final else new_auxiliary_symbol()
                target_id = (
                    output_id if is_final else new_variable(target_symbol)
                )
                binary_op = op if is_final else "XOR"
                computation_gates.append(
                    LogicGate(binary_op, (accumulator, input_symbol), target_symbol)
                )
                _append_gate_cnf(
                    clauses,
                    binary_op,
                    (variable_ids[accumulator], variable_ids[input_symbol]),
                    target_id,
                )
                accumulator = target_symbol
            return

        if op == "XOR" and len(inputs) == 1:
            computation_gates.append(LogicGate("BUF", inputs, output))
            _append_gate_cnf(clauses, "BUF", input_ids, output_id)
            return
        if op == "XNOR" and len(inputs) == 1:
            computation_gates.append(LogicGate("NOT", inputs, output))
            _append_gate_cnf(clauses, "NOT", input_ids, output_id)
            return

        computation_gates.append(LogicGate(op, inputs, output))
        _append_gate_cnf(clauses, op, input_ids, output_id)

    def add_circuit(circuit: BooleanCircuit, prefix: str) -> dict[str, str]:
        wire_symbols = {
            wire: input_symbols[index]
            for index, wire in enumerate(circuit.inputs)
        }
        for gate in circuit.gates:
            output_symbol = f"{prefix}_{gate.output}"
            input_symbols_for_gate = tuple(
                wire_symbols[wire] for wire in gate.inputs
            )
            add_gate(gate.op, input_symbols_for_gate, output_symbol)
            wire_symbols[gate.output] = output_symbol
        return wire_symbols

    good_wires = add_circuit(good, "good")
    faulty_wires = add_circuit(faulty, "faulty")
    detection_variables = []

    for index, (good_output, faulty_output) in enumerate(
        zip(good.outputs, faulty.outputs)
    ):
        detection_symbol = f"difference_{index}"
        add_gate(
            "XOR",
            (
                good_wires[good_output],
                faulty_wires[faulty_output],
            ),
            detection_symbol,
        )
        detection_variables.append(variable_ids[detection_symbol])

    detection_clause = tuple(detection_variables)
    clauses.append(detection_clause)
    return MiterCNF(
        input_symbols=input_symbols,
        variable_symbols=tuple(variable_symbols),
        clauses=tuple(tuple(clause) for clause in clauses),
        computation_gates=tuple(computation_gates),
        detection_clause=detection_clause,
    )


def _append_gate_cnf(
    clauses: list[list[int]],
    op: str,
    inputs: Tuple[int, ...],
    output: int,
) -> None:
    if op == "CONST0":
        clauses.append([-output])
    elif op == "CONST1":
        clauses.append([output])
    elif op == "BUF":
        clauses.extend(([-inputs[0], output], [inputs[0], -output]))
    elif op == "NOT":
        clauses.extend(([inputs[0], output], [-inputs[0], -output]))
    elif op == "AND":
        clauses.extend([[-output, input_id] for input_id in inputs])
        clauses.append([output, *(-input_id for input_id in inputs)])
    elif op == "NAND":
        clauses.extend([[output, input_id] for input_id in inputs])
        clauses.append([-output, *(-input_id for input_id in inputs)])
    elif op == "OR":
        clauses.extend([[-input_id, output] for input_id in inputs])
        clauses.append([-output, *inputs])
    elif op == "NOR":
        clauses.extend([[-output, -input_id] for input_id in inputs])
        clauses.append([output, *inputs])
    elif op in {"XOR", "XNOR"}:
        if len(inputs) != 2:
            raise ValueError(f"{op} CNF richiede due ingressi dopo la riduzione.")
        first, second = inputs
        xor_clauses = [
            [first, second, -output],
            [first, -second, output],
            [-first, second, output],
            [-first, -second, -output],
        ]
        if op == "XNOR":
            xor_clauses = [
                [
                    -literal if abs(literal) == output else literal
                    for literal in clause
                ]
                for clause in xor_clauses
            ]
        clauses.extend(xor_clauses)
    else:
        raise ValueError(f"Operazione logica non supportata nella CNF: {op!r}.")


def required_miter_ancillas(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
) -> int:
    """Return clean ancillas needed by the CNF-backed miter phase oracle."""

    cnf = build_miter_cnf(good, faulty)
    return len(cnf.computation_gates) + 1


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
    """Validate supplied input assignments against the miter input width."""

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
    excluded_assignments: Sequence[int] = (),
) -> None:
    """Append the phase oracle for the detection clause of the miter CNF.

    The Tseitin variables are computed from the primary-input register, so the
    search remains over inputs only. The gate-equivalence clauses are satisfied
    by construction; the final output-difference clause supplies the mark.
    """

    cnf = build_miter_cnf(good, faulty)
    inputs = list(input_qubits)
    workspace = list(workspace_qubits)
    coin_controls = list(coin_zero_controls)
    exclusions = validate_miter_solutions(
        good,
        faulty,
        excluded_assignments,
    )
    if exclusions and coin_controls:
        raise ValueError(
            "L'esclusione degli assegnamenti non è supportata insieme "
            "ai controlli della moneta."
        )

    if len(inputs) != len(cnf.input_symbols):
        raise ValueError(
            f"Attesi {len(cnf.input_symbols)} qubit di ingresso, ricevuti {len(inputs)}."
        )
    expected_workspace = (
        len(cnf.computation_gates) + 1 + (1 if exclusions else 0)
    )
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

    wire_qubits = dict(zip(cnf.input_symbols, inputs))
    for index, gate in enumerate(cnf.computation_gates):
        target = workspace[index]
        _append_compute_gate(qc, gate, wire_qubits, target)
        wire_qubits[gate.output] = target

    detection_flag = workspace[len(cnf.computation_gates)]
    detection_symbols = tuple(
        cnf.variable_symbols[variable_id - 1]
        for variable_id in cnf.detection_clause
    )
    detection_gate = LogicGate("OR", detection_symbols, "cnf_detected")
    detection_wires = {
        symbol: wire_qubits[symbol]
        for symbol in detection_symbols
    }
    _append_compute_gate(qc, detection_gate, detection_wires, detection_flag)

    if coin_controls:
        for qubit in coin_controls:
            qc.x(qubit)
        qc.h(detection_flag)
        qc.mcx(coin_controls, detection_flag)
        qc.h(detection_flag)
        for qubit in reversed(coin_controls):
            qc.x(qubit)
    elif exclusions:
        exclusion_flag = workspace[-1]
        for assignment in exclusions:
            zero_controls = [
                qubit
                for bit, qubit in enumerate(inputs)
                if not ((assignment >> bit) & 1)
            ]
            for qubit in zero_controls:
                qc.x(qubit)
            if inputs:
                qc.mcx(inputs, exclusion_flag)
            else:
                qc.x(exclusion_flag)
            for qubit in reversed(zero_controls):
                qc.x(qubit)
        qc.x(exclusion_flag)
        qc.cz(detection_flag, exclusion_flag)
        qc.x(exclusion_flag)
        for assignment in reversed(exclusions):
            zero_controls = [
                qubit
                for bit, qubit in enumerate(inputs)
                if not ((assignment >> bit) & 1)
            ]
            for qubit in zero_controls:
                qc.x(qubit)
            if inputs:
                qc.mcx(inputs, exclusion_flag)
            else:
                qc.x(exclusion_flag)
            for qubit in reversed(zero_controls):
                qc.x(qubit)
    else:
        qc.z(detection_flag)

    _append_compute_gate(qc, detection_gate, detection_wires, detection_flag)
    for index in reversed(range(len(cnf.computation_gates))):
        gate = cnf.computation_gates[index]
        _append_compute_gate(qc, gate, wire_qubits, workspace[index])


def append_miter_bit_oracle(
    qc: QuantumCircuit,
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    input_qubits: Sequence[int],
    workspace_qubits: Sequence[int],
    target_qubit: int,
) -> None:
    """Append the reversible CNF predicate ``target ^= F_f(inputs)``."""

    cnf = build_miter_cnf(good, faulty)
    inputs = list(input_qubits)
    workspace = list(workspace_qubits)
    all_qubits = inputs + workspace + [target_qubit]

    if len(inputs) != len(cnf.input_symbols):
        raise ValueError(
            f"Attesi {len(cnf.input_symbols)} qubit di ingresso, ricevuti {len(inputs)}."
        )
    if len(workspace) != len(cnf.computation_gates) + 1:
        raise ValueError(
            "Il workspace deve contenere un'ancilla per variabile ausiliaria "
            "e una per il predicato CNF."
        )
    if any(
        not isinstance(qubit, int) or isinstance(qubit, bool)
        or qubit < 0 or qubit >= qc.num_qubits
        for qubit in all_qubits
    ):
        raise ValueError("Tutti gli indici dei qubit devono esistere nel circuito.")
    if len(set(all_qubits)) != len(all_qubits):
        raise ValueError("Ingressi, workspace e target devono essere disgiunti.")

    wire_qubits = dict(zip(cnf.input_symbols, inputs))
    for index, gate in enumerate(cnf.computation_gates):
        target = workspace[index]
        _append_compute_gate(qc, gate, wire_qubits, target)
        wire_qubits[gate.output] = target

    predicate_qubit = workspace[-1]
    detection_symbols = tuple(
        cnf.variable_symbols[variable_id - 1]
        for variable_id in cnf.detection_clause
    )
    detection_gate = LogicGate("OR", detection_symbols, "cnf_detected")
    detection_wires = {
        symbol: wire_qubits[symbol]
        for symbol in detection_symbols
    }
    _append_compute_gate(qc, detection_gate, detection_wires, predicate_qubit)
    qc.cx(predicate_qubit, target_qubit)
    _append_compute_gate(qc, detection_gate, detection_wires, predicate_qubit)

    for index in reversed(range(len(cnf.computation_gates))):
        gate = cnf.computation_gates[index]
        _append_compute_gate(qc, gate, wire_qubits, workspace[index])


def search_miter_exact_quantum(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
) -> Tuple[Optional[int], int]:
    """Exhaust the input basis using the reversible CNF oracle.

    This exact fallback makes at most ``2**L`` oracle calls. With basis-state
    inputs and a noiseless simulator, each measured predicate bit is deterministic.
    """

    n_inputs = len(good.inputs)
    n_workspace = required_miter_ancillas(good, faulty)
    target_qubit = n_inputs + n_workspace
    backend = AerSimulator(method="matrix_product_state")

    for assignment in range(1 << n_inputs):
        qc = QuantumCircuit(target_qubit + 1, 1)
        for bit in range(n_inputs):
            if (assignment >> bit) & 1:
                qc.x(bit)
        append_miter_bit_oracle(
            qc,
            good,
            faulty,
            input_qubits=range(n_inputs),
            workspace_qubits=range(n_inputs, target_qubit),
            target_qubit=target_qubit,
        )
        qc.measure(target_qubit, 0)
        counts = backend.run(qc, shots=1).result().get_counts(qc)
        if counts.get("1", 0):
            return assignment, assignment + 1

    return None, 1 << n_inputs


def enumerate_miter_solutions_exact_quantum(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    excluded_assignments: Sequence[int] = (),
) -> Tuple[Tuple[int, ...], int]:
    """Measure the reversible miter for every input not already excluded."""

    exclusions = set(
        validate_miter_solutions(good, faulty, excluded_assignments)
    )
    n_inputs = len(good.inputs)
    n_workspace = required_miter_ancillas(good, faulty)
    target_qubit = n_inputs + n_workspace
    backend = AerSimulator(method="matrix_product_state")
    solutions = []
    queries = 0

    for assignment in range(1 << n_inputs):
        if assignment in exclusions:
            continue
        qc = QuantumCircuit(target_qubit + 1, 1)
        for bit in range(n_inputs):
            if (assignment >> bit) & 1:
                qc.x(bit)
        append_miter_bit_oracle(
            qc,
            good,
            faulty,
            input_qubits=range(n_inputs),
            workspace_qubits=range(n_inputs, target_qubit),
            target_qubit=target_qubit,
        )
        qc.measure(target_qubit, 0)
        counts = backend.run(qc, shots=1).result().get_counts(qc)
        queries += 1
        if counts.get("1", 0):
            solutions.append(assignment)

    return tuple(solutions), queries
