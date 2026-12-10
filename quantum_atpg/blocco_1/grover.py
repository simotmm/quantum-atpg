
"""Algoritmo di Grover per formule SAT in formato DIMACS, con Qiskit.

L'oracolo segue la costruzione strutturale CNF del documento LaTeX:
compute delle clausole in ancilla |1>, marcatura controllata della
congiunzione, uncompute. Non viene costruita una tabella di verita'.

Input identico a skw.py: una stringa DIMACS CNF.

Uso:
    from grover import run_grover
    result = run_grover(dimacs_string)

La simulazione Statevector e' esponenziale ed e' destinata a istanze piccole.
"""

from __future__ import annotations

import math
from time import perf_counter
from typing import Dict, List, Optional, Sequence

import numpy as np

from qiskit import QuantumCircuit, transpile
from qiskit.quantum_info import Statevector

from qiskit_aer import AerSimulator

# Riutilizza esattamente il parser e la semantica DIMACS di skw.py.
from qw_skw import _parse_dimacs, _soluzioni
from miter_oracle import (
    BooleanCircuit,
    _boyer_attempt_budget,
    append_miter_bit_oracle,
    append_miter_phase_oracle,
    enumerate_miter_solutions_by_exhaustive_oracle_queries,
    evaluate_miter_assignment,
    required_miter_ancillas,
    sample_input_assignment,
    _search_unknown_k,
    validate_miter_solutions,
)


# ============================================================
# SIMULATORE AER
# ============================================================

def _simula_aer(
    qc: QuantumCircuit,
    method: str = "statevector"
) -> Statevector:
    """Simula il circuito utilizzando Qiskit AerSimulator.

    Restituisce lo stato quantistico finale.
    """

    valid_methods = {
        "statevector",
        "matrix_product_state"
    }

    if method not in valid_methods:
        raise ValueError(
            f"Metodo Aer non valido: {method}. "
            f"Metodi supportati: {valid_methods}"
        )

    simulator = AerSimulator(
        method=method
    )

    # Copia il circuito originale.
    circuit = qc.copy()

    # Salva lo stato quantistico finale.
    circuit.save_statevector()

    # Transpilazione per il backend Aer.
    transpiled_circuit = transpile(
        circuit,
        simulator,
        optimization_level=0
    )

    # Esecuzione.
    result = simulator.run(
        transpiled_circuit
    ).result()

    if not result.success:
        raise RuntimeError(
            f"Errore AerSimulator: {result.status}"
        )

    # Recupera lo stato finale.
    statevector = result.get_statevector(
        transpiled_circuit
    )

    return Statevector(
        np.asarray(statevector)
    )


# ============================================================
# SELEZIONE DEL SIMULATORE
# ============================================================

def _simula(
    qc: QuantumCircuit,
    simulator: str,
    aer_method: str
) -> Statevector:
    """Seleziona il simulatore quantistico."""

    if simulator == "statevector":

        return Statevector.from_instruction(
            qc
        )

    elif simulator == "aer":

        return _simula_aer(
            qc,
            method=aer_method
        )

    else:

        raise ValueError(
            "Simulatore non valido. "
            "Usare 'statevector' oppure 'aer'."
        )


# ============================================================
# ORACOLO CNF
# ============================================================

def _clause_false_pattern(clause: Sequence[int]) -> List[tuple[int, int]]:
    """Restituisce (indice_qubit, valore_falso) per ciascun letterale.

    DIMACS: +i e' x_i, falso per x_i=0; -i e' not x_i, falso per x_i=1.
    """
    return [(abs(lit) - 1, 0 if lit > 0 else 1) for lit in clause]


def _compute_clauses(qc: QuantumCircuit, n_vars: int,
                     clauses: Sequence[Sequence[int]], ancillas: Sequence[int]) -> None:
    """Calcola C_j(x) in ancilla inizializzate a |1>.

    L'ancilla viene invertita esattamente quando la clausola e' falsa,
    quindi |1> -> |1 xor not(C_j)> = |C_j>.
    """
    for clause, target in zip(clauses, ancillas):
        pattern = _clause_false_pattern(clause)
        # Le clausole vuote sono sempre false: l'ancilla |1> va invertita.
        if not pattern:
            qc.x(target)
            continue

        open_controls = [q for q, value in pattern if value == 0]
        for q in open_controls:
            qc.x(q)
        controls = [q for q, _ in pattern]
        if len(controls) == 1:
            qc.cx(controls[0], target)
        else:
            qc.mcx(controls, target)
        for q in reversed(open_controls):
            qc.x(q)


def _mark_all_clauses(qc: QuantumCircuit, ancillas: Sequence[int]) -> None:
    """Applica O_and = C^(m-1)Z alle ancilla delle clausole."""
    m = len(ancillas)
    if m == 0:
        # CNF senza clausole: F(x)=1 per ogni assegnamento.
        return
    if m == 1:
        qc.z(ancillas[0])
        return
    target = ancillas[-1]
    controls = list(ancillas[:-1])
    qc.h(target)
    qc.mcx(controls, target)
    qc.h(target)


def _phase_oracle_cnf(qc: QuantumCircuit, n_vars: int,
                      clauses: Sequence[Sequence[int]], ancillas: Sequence[int]) -> None:
    """O_F^str = U_C^dagger O_and U_C; le ancilla devono partire da |1^m>."""
    _compute_clauses(qc, n_vars, clauses, ancillas)
    _mark_all_clauses(qc, ancillas)
    _compute_clauses(qc, n_vars, clauses, ancillas)  # ogni U_j e' auto-inversa


# ============================================================
# DIFFUSORE DI GROVER
# ============================================================

def _diffuser(qc: QuantumCircuit, search_qubits: Sequence[int]) -> None:
    """Diffusore D=2|s><s|-I, a meno di una fase globale irrilevante."""
    n = len(search_qubits)
    for q in search_qubits:
        qc.h(q)
        qc.x(q)

    # MCZ su |11...1>, realizzato come H-MCX-H sull'ultimo qubit.
    if n == 1:
        qc.z(search_qubits[0])
    else:
        target = search_qubits[-1]
        qc.h(target)
        qc.mcx(list(search_qubits[:-1]), target)
        qc.h(target)

    for q in search_qubits:
        qc.x(q)
        qc.h(q)


# ============================================================
# CIRCUITO INIZIALE
# ============================================================

def _initial_circuit(n_vars: int, clauses: Sequence[Sequence[int]]) -> QuantumCircuit:
    n_ancillas = len(clauses)
    qc = QuantumCircuit(n_vars + n_ancillas)
    search = list(range(n_vars))
    ancillas = list(range(n_vars, n_vars + n_ancillas))

    # |s> = H^L |0^L>; ancilla di clausola in |1^m>.
    for q in search:
        qc.h(q)
    for q in ancillas:
        qc.x(q)
    return qc


# ============================================================
# ITERAZIONE DI GROVER
# ============================================================

def _append_grover_iteration(qc: QuantumCircuit, n_vars: int,
                             clauses: Sequence[Sequence[int]]) -> None:
    ancillas = list(range(n_vars, n_vars + len(clauses)))
    search = list(range(n_vars))
    _phase_oracle_cnf(qc, n_vars, clauses, ancillas)
    _diffuser(qc, search)


# ============================================================
# PROBABILITA' DI SUCCESSO
# ============================================================

def _success_probability(state: Statevector, n_vars: int,
                         solutions: Sequence[int]) -> float:
    if not solutions:
        return 0.0
    probabilities = state.probabilities()
    mask = (1 << n_vars) - 1
    solution_set = set(solutions)
    return float(sum(p for basis, p in enumerate(probabilities)
                     if (basis & mask) in solution_set))


def _initial_miter_circuit(n_vars: int, n_ancillas: int) -> QuantumCircuit:
    qc = QuantumCircuit(n_vars + n_ancillas)
    for qubit in range(n_vars):
        qc.h(qubit)
    return qc


def _append_grover_miter_iteration(
    qc: QuantumCircuit,
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    n_vars: int,
    n_ancillas: int,
    excluded_assignments: Sequence[int] = (),
) -> None:
    append_miter_phase_oracle(
        qc,
        good,
        faulty,
        input_qubits=list(range(n_vars)),
        workspace_qubits=list(range(n_vars, n_vars + n_ancillas)),
        excluded_assignments=excluded_assignments,
    )
    _diffuser(qc, list(range(n_vars)))


# ============================================================
# ALGORITMO PRINCIPALE
# ============================================================

def run_grover(
    dimacs: str,
    simulator: str = "aer",
    aer_method: str = "statevector"
) -> Dict[str, object]:
    """Esegue Grover su una formula DIMACS e restituisce probabilita' e risultato.

    Il parser e' lo stesso di skw.py. Per istanze piccole K viene contato per
    enumerazione classica, come nella sezione implementativa del documento;
    l'oracolo quantistico, invece, e' strutturale e non enumera gli assegnamenti.

    Parametri:
        dimacs: Formula CNF in formato DIMACS.
        simulator: 'aer' oppure 'statevector'.
        aer_method: 'statevector' oppure 'matrix_product_state'.

    """

    n_vars, n_clauses, clauses = _parse_dimacs(dimacs)
    n_states = 1 << n_vars
    solutions = _soluzioni(n_vars, clauses)
    k = len(solutions)

    if k == 0 or k == n_states:
        optimal_iterations = 0
    else:
        theta = math.asin(math.sqrt(k / n_states))
        optimal_iterations = max(0, math.floor(math.pi / (4 * theta)))

    qc = _initial_circuit(n_vars, clauses)
    history: List[float] = []
    best_iteration = 0
    best_probability = -1.0

    for iteration in range(optimal_iterations + 1):

        # Simulazione dello stato quantistico.
        state = _simula(
            qc,
            simulator,
            aer_method
        )

        probability = _success_probability(
            state,
            n_vars,
            solutions
        )

        history.append(probability)

        if probability > best_probability:
            best_probability = probability
            best_iteration = iteration

        if iteration < optimal_iterations:
            _append_grover_iteration(qc, n_vars, clauses)

    best_assignment = None
    per_solution = {}

    if solutions:

        best_circuit = _initial_circuit(
            n_vars,
            clauses
        )

        for _ in range(best_iteration):
            _append_grover_iteration(
                best_circuit,
                n_vars,
                clauses
            )

        # Recupero dello stato alla migliore iterazione.
        best_state = _simula(
            best_circuit,
            simulator,
            aer_method
        )

        probs = best_state.probabilities()

        mask = n_states - 1

        per_solution = {
            x: float(sum(p for basis, p in enumerate(probs) if (basis & mask) == x))
            for x in solutions
        }

        chosen = max(
            solutions,
            key=per_solution.get
        )

        best_assignment = "".join(
            str((chosen >> i) & 1)
            for i in range(n_vars)
        )

    return {
        "simulator": simulator,

        "aer_method": (
            aer_method if simulator == "aer" else None
        ),

        "n_variables": n_vars,
        "n_clauses": n_clauses,
        "n_states": n_states,
        "n_solutions": k,

        "solution_assignments": [
            "".join(str((x >> i) & 1) for i in range(n_vars))
            for x in solutions
        ],

        "optimal_iterations": optimal_iterations,
        "best_iteration": best_iteration,

        "success_probability": max(
            0.0,
            best_probability
        ),

        "best_assignment": best_assignment,

        "solution_probabilities": {
            "".join(str((x >> i) & 1) for i in range(n_vars)): p
            for x, p in per_solution.items()
        },

        "history": history,

        "warning": (
            "Simulazione esponenziale con Qiskit Statevector: adatta solo a istanze piccole."
            if n_vars >= 20 else None
        ),
    }


def _append_zero_phase_reflection(
    circuit: QuantumCircuit,
    qubits: Sequence[int],
    phase: float,
) -> None:
    for qubit in qubits:
        circuit.h(qubit)
        circuit.x(qubit)

    if len(qubits) == 1:
        circuit.p(phase, qubits[0])
    else:
        circuit.mcp(phase, list(qubits[:-1]), qubits[-1])

    for qubit in reversed(qubits):
        circuit.x(qubit)
        circuit.h(qubit)


def _phase_matched_iterations(
    n_states: int,
    n_solutions: int,
) -> tuple[int, float, float, bool]:
    theta = math.asin(math.sqrt(n_solutions / n_states))
    if math.isclose(theta, math.pi / 2, abs_tol=1e-14):
        return 0, math.pi, math.pi, False

    rounds = max(
        0,
        math.floor((math.pi / 2 - theta) / (2 * theta)),
    )
    reached_amplitude = (2 * rounds + 1) * theta
    good_amplitude = math.sin(reached_amplitude)
    bad_amplitude = math.cos(reached_amplitude)
    if math.isclose(bad_amplitude, 0.0, abs_tol=1e-14):
        return rounds, math.pi, math.pi, False

    sine = math.sin(theta)
    cosine = math.cos(theta)
    cosine_oracle_phase = (
        (sine**2 - 0.5)
        * bad_amplitude
        / (cosine * sine * good_amplitude)
    )
    if abs(cosine_oracle_phase) > 1 + 1e-12:
        raise ArithmeticError(
            "Non esiste una fase finale reale per i parametri calcolati."
        )
    oracle_phase = math.acos(
        max(-1.0, min(1.0, cosine_oracle_phase))
    )
    overlap = (
        sine * good_amplitude * np.exp(1j * oracle_phase)
        + cosine * bad_amplitude
    )
    diffuser_phase_factor = 1 - bad_amplitude / (cosine * overlap)
    if not math.isclose(
        abs(diffuser_phase_factor),
        1.0,
        rel_tol=1e-10,
        abs_tol=1e-10,
    ):
        raise ArithmeticError(
            "Il phase matching finale non produce una fase unitaria."
        )
    return (
        rounds,
        oracle_phase,
        float(np.angle(diffuser_phase_factor)),
        True,
    )


def _build_phase_matched_miter_circuit(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    n_solutions: int,
) -> tuple[QuantumCircuit, int, int]:
    n_inputs = len(good.inputs)
    n_states = 1 << n_inputs
    n_workspace = required_miter_ancillas(good, faulty)
    rounds, oracle_phase, diffuser_phase, use_final_round = (
        _phase_matched_iterations(n_states, n_solutions)
    )
    circuit = QuantumCircuit(n_inputs + n_workspace)
    positions = list(range(n_inputs))
    workspace = list(range(n_inputs, n_inputs + n_workspace))

    for qubit in positions:
        circuit.h(qubit)

    for _ in range(rounds):
        append_miter_phase_oracle(
            circuit,
            good,
            faulty,
            positions,
            workspace,
        )
        _append_zero_phase_reflection(circuit, positions, math.pi)

    if use_final_round:
        append_miter_phase_oracle(
            circuit,
            good,
            faulty,
            positions,
            workspace,
            mark_phase=oracle_phase,
        )
        _append_zero_phase_reflection(
            circuit,
            positions,
            diffuser_phase,
        )

    return circuit, rounds + int(use_final_round), n_workspace


def _miter_success_probability(
    circuit: QuantumCircuit,
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    n_workspace: int,
) -> float:
    n_inputs = len(good.inputs)
    target = n_inputs + n_workspace
    measured_circuit = QuantumCircuit(target + 1)
    measured_circuit.compose(circuit, inplace=True)
    append_miter_bit_oracle(
        measured_circuit,
        good,
        faulty,
        input_qubits=range(n_inputs),
        workspace_qubits=range(n_inputs, target),
        target_qubit=target,
    )
    probabilities = Statevector.from_instruction(
        measured_circuit
    ).probabilities()
    return float(
        sum(
            probability
            for basis, probability in enumerate(probabilities)
            if (basis >> target) & 1
        )
    )


def _run_grover_exact_miter(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    *,
    counting_repetitions: int = 32,
    max_counting_qubits: int = 22,
    max_counting_queries: int = 10_000,
) -> Dict[str, object]:
    from quantum_counting import run_quantum_counting

    started = perf_counter()
    counting = run_quantum_counting(
        good,
        faulty,
        repetitions=counting_repetitions,
        max_qubits=max_counting_qubits,
        max_oracle_queries=max_counting_queries,
    )
    n_inputs = len(good.inputs)
    n_states = 1 << n_inputs
    n_workspace = required_miter_ancillas(good, faulty)
    metrics: Dict[str, object] = {
        "theoretical_success_probability": None,
        "conditional_theoretical_success_probability": None,
        "simulated_success_probability": None,
        "iterations": 0,
        "oracle_queries": counting["oracle_queries"],
        "gate_count": counting["gate_count"],
        "circuit_depth": counting["circuit_depth"],
        "total_circuit_depth": counting["total_circuit_depth"],
        "n_qubits": counting["n_qubits"],
        "simulation_seconds": 0.0,
        "counting": counting,
    }

    def result(
        status: str,
        *,
        assignment: Optional[int] = None,
        n_solutions: Optional[int] = None,
        warning: Optional[str] = None,
    ) -> Dict[str, object]:
        assignment_text = (
            "".join(
                str((assignment >> bit) & 1)
                for bit in range(n_inputs)
            )
            if assignment is not None
            else None
        )
        return {
            "oracle": "miter",
            "simulator": "statevector",
            "aer_method": None,
            "n_variables": n_inputs,
            "n_outputs": len(good.outputs),
            "n_miter_ancillas": n_workspace,
            "n_states": n_states,
            "n_solutions": n_solutions,
            "solution_assignments": None,
            "best_iteration": metrics["iterations"],
            "sampled_iteration": None,
            "iteration_strategy": "quantum_counting_phase_matched",
            "iteration_interval": None,
            "search_attempts": 1,
            "max_search_attempts": 1,
            "search_status": status,
            "success_probability": metrics[
                "theoretical_success_probability"
            ],
            "simulated_success_probability": metrics[
                "simulated_success_probability"
            ],
            "best_assignment": assignment_text,
            "detected_assignment": assignment_text,
            "sampled_assignment": assignment_text,
            "sample_detected": assignment is not None,
            "solution_probabilities": {},
            "history": [],
            "exact_metrics": metrics,
            "warning": warning,
        }

    if counting["status"] != "estimated":
        metrics["simulation_seconds"] = perf_counter() - started
        return result(
            str(counting["status"]),
            warning=str(counting["warning"]),
        )

    n_solutions = int(counting["estimated_solutions"])
    confidence = float(counting["confidence_lower_bound"])
    if n_solutions == 0:
        metrics["simulation_seconds"] = perf_counter() - started
        metrics["estimated_solutions"] = 0
        return result(
            "inconclusive",
            n_solutions=0,
            warning=(
                "Quantum counting stima K=0 con confidenza finita; "
                "l'assenza di soluzioni non è certificata."
            ),
        )

    circuit, iterations, n_workspace = _build_phase_matched_miter_circuit(
        good,
        faulty,
        n_solutions,
    )
    state = Statevector.from_instruction(circuit)
    simulated_probability = _miter_success_probability(
        circuit,
        good,
        faulty,
        n_workspace,
    )
    sampled_basis = int(
        np.random.choice(state.dim, p=state.probabilities())
    )
    assignment = sampled_basis & (n_states - 1)
    verified = evaluate_miter_assignment(good, faulty, assignment)
    metrics.update({
        "iterations": iterations,
        "oracle_queries": int(counting["oracle_queries"]) + iterations,
        "gate_count": (
            int(counting["gate_count"]) + int(circuit.size())
        ),
        "circuit_depth": max(
            int(counting["circuit_depth"]),
            int(circuit.depth()),
        ),
        "total_circuit_depth": (
            int(counting["total_circuit_depth"]) + int(circuit.depth())
        ),
        "n_qubits": max(
            int(counting["n_qubits"]),
            int(circuit.num_qubits),
        ),
        "simulation_seconds": perf_counter() - started,
        "simulated_success_probability": simulated_probability,
        "estimated_solutions": n_solutions,
        "theoretical_success_probability": confidence,
        "conditional_theoretical_success_probability": 1.0,
    })
    if not verified:
        metrics["theoretical_success_probability"] = None
        metrics["conditional_theoretical_success_probability"] = None
        return result(
            "inconclusive",
            n_solutions=n_solutions,
            warning=(
                "Il campione non soddisfa il miter: la stima di K non è "
                "stata confermata; nessuna probabilità unitaria è dichiarata."
            ),
        )

    return result(
        "found",
        assignment=assignment,
        n_solutions=n_solutions,
        warning=(
            "La probabilità condizionata a K corretto è unitaria; la "
            "probabilità complessiva è limitata dalla confidenza finita "
            "del quantum counting."
        ),
    )


def run_grover_miter(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    solution_assignments: Optional[Sequence[int]],
    simulator: str = "aer",
    aer_method: str = "statevector",
    excluded_assignments: Sequence[int] = (),
    exact_search: bool = False,
) -> Dict[str, object]:
    """Run Grover on a reversible miter, optionally using known solutions."""

    if exact_search:
        if excluded_assignments:
            raise ValueError(
                "La ricerca esatta non supporta l'esclusione di assegnamenti."
            )
        return _run_grover_exact_miter(good, faulty)

    n_vars = len(good.inputs)
    n_states = 1 << n_vars
    exclusions = validate_miter_solutions(
        good,
        faulty,
        excluded_assignments,
    )
    if solution_assignments is not None and exclusions:
        raise ValueError(
            "Non si possono combinare soluzioni note ed esclusioni "
            "nella stessa ricerca di Grover."
        )
    n_ancillas = required_miter_ancillas(good, faulty) + (
        1 if exclusions else 0
    )
    if solution_assignments is None:
        def sample(iterations: int) -> int:
            qc = _initial_miter_circuit(n_vars, n_ancillas)
            for _ in range(iterations):
                _append_grover_miter_iteration(
                    qc,
                    good,
                    faulty,
                    n_vars,
                    n_ancillas,
                    exclusions,
                )
            return sample_input_assignment(
                _simula(qc, simulator, aer_method),
                n_vars,
            )

        def verify(assignment: int) -> Optional[int]:
            return (
                assignment
                if assignment not in exclusions
                and evaluate_miter_assignment(good, faulty, assignment)
                else None
            )

        maximum_interval = max(1, math.ceil(math.sqrt(n_states)))
        maximum_attempts = _boyer_attempt_budget(maximum_interval)
        (
            sampled_iteration,
            sampled_assignment,
            detected_assignment,
            attempts_used,
            interval,
        ) = _search_unknown_k(
            maximum_interval,
            sample,
            verify,
            maximum_attempts,
        )

        if detected_assignment is None:
            sampled_text = (
                "".join(
                    str((sampled_assignment >> bit) & 1)
                    for bit in range(n_vars)
                )
                if sampled_assignment is not None
                else None
            )
            return {
                "oracle": "miter",
                "simulator": simulator,
                "aer_method": aer_method if simulator == "aer" else None,
                "n_variables": n_vars,
                "n_outputs": len(good.outputs),
                "n_miter_ancillas": n_ancillas,
                "n_states": n_states,
                "n_solutions": None,
                "solution_assignments": None,
                "optimal_iterations": None,
                "best_iteration": None,
                "sampled_iteration": sampled_iteration,
                "iteration_strategy": "boyer_increasing_intervals",
                "iteration_interval": [0, interval - 1],
                "search_attempts": attempts_used,
                "max_search_attempts": maximum_attempts,
                "search_status": "aborted",
                "success_probability": None,
                "best_assignment": None,
                "detected_assignment": None,
                "sampled_assignment": sampled_text,
                "sample_detected": False,
                "solution_probabilities": {},
                "history": [],
                "warning": (
                    "Budget di ricerca esaurito; il fault non e' classificato "
                    "come undetectable."
                ),
            }

        assignment_text = "".join(
            str((sampled_assignment >> bit) & 1)
            for bit in range(n_vars)
        )
        detected_text = "".join(
            str((detected_assignment >> bit) & 1)
            for bit in range(n_vars)
        )
        return {
            "oracle": "miter",
            "simulator": simulator,
            "aer_method": aer_method if simulator == "aer" else None,
            "n_variables": n_vars,
            "n_outputs": len(good.outputs),
            "n_miter_ancillas": n_ancillas,
            "n_states": n_states,
            "n_solutions": None,
            "solution_assignments": None,
            "optimal_iterations": None,
            "best_iteration": None,
            "sampled_iteration": sampled_iteration,
            "iteration_strategy": "boyer_increasing_intervals",
            "iteration_interval": [0, interval - 1],
            "search_attempts": attempts_used,
            "max_search_attempts": maximum_attempts,
            "search_status": "found",
            "success_probability": None,
            "best_assignment": detected_text,
            "detected_assignment": detected_text,
            "sampled_assignment": assignment_text,
            "sample_detected": sampled_assignment == detected_assignment,
            "solution_probabilities": {},
            "history": [],
            "warning": (
                "La simulazione statevector e' esponenziale ed e' adatta solo a istanze piccole."
                if n_vars >= 20 else None
            ),
        }

    solutions = validate_miter_solutions(good, faulty, solution_assignments)
    n_solutions = len(solutions)

    if n_solutions == 0 or n_solutions == n_states:
        optimal_iterations = 0
    else:
        theta = math.asin(math.sqrt(n_solutions / n_states))
        optimal_iterations = max(0, math.floor(math.pi / (4 * theta)))

    qc = _initial_miter_circuit(n_vars, n_ancillas)
    history: List[float] = []
    best_iteration = 0
    best_probability = -1.0

    for iteration in range(optimal_iterations + 1):
        state = _simula(qc, simulator, aer_method)
        probability = _success_probability(state, n_vars, solutions)
        history.append(probability)

        if probability > best_probability:
            best_probability = probability
            best_iteration = iteration

        if iteration < optimal_iterations:
            _append_grover_miter_iteration(
                qc, good, faulty, n_vars, n_ancillas
            )

    per_solution: Dict[int, float] = {}
    best_assignment = None
    if solutions:
        best_circuit = _initial_miter_circuit(n_vars, n_ancillas)
        for _ in range(best_iteration):
            _append_grover_miter_iteration(
                best_circuit, good, faulty, n_vars, n_ancillas
            )

        probabilities = _simula(
            best_circuit, simulator, aer_method
        ).probabilities()
        position_mask = n_states - 1
        per_solution = {
            assignment: float(
                sum(
                    probability
                    for basis, probability in enumerate(probabilities)
                    if (basis & position_mask) == assignment
                )
            )
            for assignment in solutions
        }
        chosen = max(solutions, key=per_solution.get)
        best_assignment = "".join(
            str((chosen >> bit) & 1) for bit in range(n_vars)
        )

    return {
        "oracle": "miter",
        "simulator": simulator,
        "aer_method": aer_method if simulator == "aer" else None,
        "n_variables": n_vars,
        "n_outputs": len(good.outputs),
        "n_miter_ancillas": n_ancillas,
        "n_states": n_states,
        "n_solutions": n_solutions,
        "solution_assignments": [
            "".join(str((x >> bit) & 1) for bit in range(n_vars))
            for x in solutions
        ],
        "optimal_iterations": optimal_iterations,
        "best_iteration": best_iteration,
        "success_probability": max(0.0, best_probability),
        "best_assignment": best_assignment,
        "solution_probabilities": {
            "".join(str((x >> bit) & 1) for bit in range(n_vars)): probability
            for x, probability in per_solution.items()
        },
        "history": history,
        "warning": (
            "La simulazione statevector e' esponenziale ed e' adatta solo a istanze piccole."
            if n_vars >= 20 else None
        ),
    }


def enumerate_miter_solutions_quantum(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    simulator: str = "aer",
    aer_method: str = "statevector",
) -> Dict[str, object]:
    """Enumerate all miter solutions with iterative Grover and exact completion.

    Each Grover round excludes witnesses already found. If bounded Boyer
    search aborts, a deterministic reversible-oracle scan checks the remaining
    input basis states so the returned set is complete.
    """

    n_variables = len(good.inputs)
    n_states = 1 << n_variables
    solutions: list[int] = []
    search_calls = 0
    grover_solutions = 0
    exact_queries = 0

    while len(solutions) < n_states:
        search_calls += 1
        result = run_grover_miter(
            good,
            faulty,
            None,
            simulator=simulator,
            aer_method=aer_method,
            excluded_assignments=solutions,
        )
        search_status = result.get("search_status")
        if search_status == "found":
            assignment_text = result.get("detected_assignment")
            if not isinstance(assignment_text, str):
                raise RuntimeError(
                    "Grover ha riportato found senza un assegnamento."
                )
            if len(assignment_text) != n_variables or any(
                bit not in "01" for bit in assignment_text
            ):
                raise RuntimeError(
                    "Grover ha restituito un assegnamento non valido."
                )
            assignment = sum(
                int(bit) << index
                for index, bit in enumerate(assignment_text)
            )
            if (
                assignment in solutions
                or not evaluate_miter_assignment(
                    good,
                    faulty,
                    assignment,
                )
            ):
                raise RuntimeError(
                    "Grover ha restituito un assegnamento duplicato o "
                    "non rilevante."
                )
            solutions.append(assignment)
            grover_solutions += 1
            continue

        if search_status != "aborted":
            raise RuntimeError(
                f"Esito Grover inatteso durante l'enumerazione: "
                f"{search_status!r}."
            )

        remaining, exact_queries = (
            enumerate_miter_solutions_by_exhaustive_oracle_queries(
                good,
                faulty,
                excluded_assignments=solutions,
            )
        )
        solutions.extend(remaining)
        break

    ordered_solutions = sorted(solutions)
    return {
        "solution_assignments": ordered_solutions,
        "n_solutions": len(ordered_solutions),
        "quantum_search_calls": search_calls,
        "grover_solutions_found": grover_solutions,
        "exact_completion_queries": exact_queries,
        "completion_method": (
            "iterative_grover_with_exhaustive_oracle_query_completion"
        ),
    }


# ============================================================
# ESEMPIO DI UTILIZZO
# ============================================================

if __name__ == "__main__":

    example = """p cnf 3 3
1 2 0
-1 3 0
-2 -3 0
"""

    print("\n===== GROVER + AER SIMULATOR =====\n")

    result = run_grover(
        example,
        simulator="aer",
        aer_method="statevector"
    )

    for key, value in result.items():
        print(f"{key}: {value}")

    # --------------------------------------------------------
    # Confronto Statevector e AerSimulator
    # --------------------------------------------------------

    print("\n===== CONFRONTO SIMULATORI =====\n")

    result_statevector = run_grover(
        example,
        simulator="statevector"
    )

    result_aer = run_grover(
        example,
        simulator="aer",
        aer_method="statevector"
    )

    print(
        "Statevector:",
        result_statevector["success_probability"]
    )

    print(
        "AerSimulator:",
        result_aer["success_probability"]
    )

    print(
        "Differenza:",
        abs(
            result_statevector["success_probability"]
            - result_aer["success_probability"]
        )
    )
