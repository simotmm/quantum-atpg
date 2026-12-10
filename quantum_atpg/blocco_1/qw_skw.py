
from __future__ import annotations

import math
from typing import Dict, List, Sequence, Tuple, Optional

import numpy as np

from qiskit import QuantumCircuit, transpile
from qiskit.quantum_info import Statevector
from qiskit.circuit.library import StatePreparation, DiagonalGate

from qiskit_aer import AerSimulator

from miter_oracle import (
    BooleanCircuit,
    _boyer_attempt_budget,
    append_miter_phase_oracle,
    evaluate_miter_assignment,
    required_miter_ancillas,
    sample_input_assignment,
    _search_unknown_k,
    validate_miter_solutions,
)


# ============================================================
# 1. PARSING DIMACS
# ============================================================

def _parse_dimacs(
    dimacs: str
) -> Tuple[int, int, List[List[int]]]:

    if not isinstance(dimacs, str):
        raise TypeError(
            "dimacs deve essere una stringa in formato DIMACS."
        )

    n_vars = None
    n_clauses = None

    tokens: List[int] = []

    for raw_line in dimacs.splitlines():

        line = raw_line.strip()

        if not line or line.startswith("c"):
            continue

        if line.startswith("p"):

            parts = line.split()

            if len(parts) != 4 or parts[1].lower() != "cnf":
                raise ValueError(
                    "Header DIMACS non valido: atteso 'p cnf n m'."
                )

            if n_vars is not None:
                raise ValueError("Header DIMACS duplicato.")

            n_vars = int(parts[2])
            n_clauses = int(parts[3])

            if n_vars < 1 or n_clauses < 0:
                raise ValueError(
                    "Numero di variabili o clausole non valido."
                )

            continue

        if n_vars is None:
            raise ValueError(
                "Header DIMACS mancante o non iniziale."
            )

        for item in line.split():

            try:
                tokens.append(int(item))

            except ValueError as exc:

                raise ValueError(
                    f"Token DIMACS non numerico: {item!r}"
                ) from exc

    if n_vars is None or n_clauses is None:
        raise ValueError("Header DIMACS mancante.")

    clauses: List[List[int]] = []
    current: List[int] = []

    for lit in tokens:

        if lit == 0:

            clauses.append(current)
            current = []

        else:

            if abs(lit) > n_vars:

                raise ValueError(
                    f"Letterale {lit} fuori dal range."
                )

            current.append(lit)

    if current:
        raise ValueError(
            "L'ultima clausola DIMACS non termina con 0."
        )

    if len(clauses) != n_clauses:

        raise ValueError(
            f"Header dichiara {n_clauses} clausole, "
            f"ma ne sono state lette {len(clauses)}."
        )

    return n_vars, n_clauses, clauses


# ============================================================
# 2. VERIFICA SAT
# ============================================================

def _soddisfa(
    assignment: int,
    clauses: Sequence[Sequence[int]]
) -> bool:

    for clause in clauses:

        clause_true = False

        for lit in clause:

            value = (
                assignment >> (abs(lit) - 1)
            ) & 1

            if (
                lit > 0 and value == 1
            ) or (
                lit < 0 and value == 0
            ):

                clause_true = True
                break

        if not clause_true:
            return False

    return True


def _soluzioni(
    n_vars: int,
    clauses: Sequence[Sequence[int]]
) -> List[int]:

    return [
        x
        for x in range(1 << n_vars)
        if _soddisfa(x, clauses)
    ]


# ============================================================
# 3. GROVER COIN
# ============================================================

def _grover_coin(
    n_directions: int
) -> Tuple[np.ndarray, np.ndarray]:

    n_coin_qubits = max(
        1,
        math.ceil(math.log2(n_directions))
    )

    coin_dim = 1 << n_coin_qubits

    coin_state = np.zeros(
        coin_dim,
        dtype=complex
    )

    coin_state[:n_directions] = (
        1 / math.sqrt(n_directions)
    )

    grover = (
        2 * np.outer(
            coin_state,
            coin_state.conjugate()
        )
        - np.eye(coin_dim)
    )

    return grover, coin_state


# ============================================================
# 4. PREPARAZIONE STATO
# ============================================================

def _prepara_stato(
    n_vars: int,
    coin_state: np.ndarray
) -> QuantumCircuit:

    n_coin_qubits = int(
        round(math.log2(len(coin_state)))
    )

    qc = QuantumCircuit(
        n_vars + n_coin_qubits
    )

    position_qubits = list(
        range(n_vars)
    )

    coin_qubits = list(
        range(n_vars, n_vars + n_coin_qubits)
    )

    for q in position_qubits:
        qc.h(q)

    qc.prepare_state(
        coin_state,
        coin_qubits,
        label="|s_C>"
    )

    return qc


def _prepara_stato_miter(
    n_vars: int,
    coin_state: np.ndarray,
    n_miter_ancillas: int,
) -> QuantumCircuit:
    n_coin_qubits = int(round(math.log2(len(coin_state))))
    qc = QuantumCircuit(n_vars + n_coin_qubits + n_miter_ancillas)
    position_qubits = list(range(n_vars))
    coin_qubits = list(range(n_vars, n_vars + n_coin_qubits))

    for qubit in position_qubits:
        qc.h(qubit)
    qc.prepare_state(coin_state, coin_qubits, label="|s_C>")
    return qc


# ============================================================
# 5. COIN MARCATA SKW
# ============================================================

def _applica_coin_marcata_skw(
    qc: QuantumCircuit,
    n_vars: int,
    n_coin_qubits: int,
    solutions: Sequence[int],
    coin_state: np.ndarray
) -> None:

    coin_qubits = list(
        range(n_vars, n_vars + n_coin_qubits)
    )

    position_qubits = list(
        range(n_vars)
    )

    coin_dim = 1 << n_coin_qubits
    position_dim = 1 << n_vars

    preparation = StatePreparation(
        coin_state
    )

    qc.append(
        preparation.inverse(),
        coin_qubits
    )

    diagonal = np.ones(
        coin_dim * position_dim,
        dtype=complex
    )

    for x in solutions:
        diagonal[x] = -1

    marking_gate = DiagonalGate(
        diagonal
    )

    qc.append(
        marking_gate,
        position_qubits + coin_qubits
    )

    coin_reflection = np.full(
        coin_dim,
        -1.0,
        dtype=complex
    )

    coin_reflection[0] = 1.0

    coin_gate = DiagonalGate(
        coin_reflection
    )

    qc.append(
        coin_gate,
        coin_qubits
    )

    qc.append(
        preparation,
        coin_qubits
    )


def _applica_coin_marcata_skw_miter(
    qc: QuantumCircuit,
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    n_vars: int,
    n_coin_qubits: int,
    n_miter_ancillas: int,
    coin_state: np.ndarray,
) -> None:
    position_qubits = list(range(n_vars))
    coin_qubits = list(range(n_vars, n_vars + n_coin_qubits))
    workspace_qubits = list(
        range(
            n_vars + n_coin_qubits,
            n_vars + n_coin_qubits + n_miter_ancillas,
        )
    )

    preparation = StatePreparation(coin_state)
    qc.append(preparation.inverse(), coin_qubits)
    append_miter_phase_oracle(
        qc,
        good,
        faulty,
        input_qubits=position_qubits,
        workspace_qubits=workspace_qubits,
        coin_zero_controls=coin_qubits,
    )

    coin_reflection = np.full(len(coin_state), -1.0, dtype=complex)
    coin_reflection[0] = 1.0
    qc.append(DiagonalGate(coin_reflection), coin_qubits)
    qc.append(preparation, coin_qubits)


# ============================================================
# 6. SHIFT SKW
# ============================================================

def _applica_shift(
    qc: QuantumCircuit,
    n_vars: int
) -> None:

    n_coin_qubits = max(
        1,
        math.ceil(math.log2(n_vars))
    )

    coin_qubits = list(
        range(n_vars, n_vars + n_coin_qubits)
    )

    position_qubits = list(
        range(n_vars)
    )

    for direction in range(n_vars):

        zero_controls = [
            coin_qubits[b]
            for b in range(n_coin_qubits)
            if ((direction >> b) & 1) == 0
        ]

        for q in zero_controls:
            qc.x(q)

        qc.mcx(
            coin_qubits,
            position_qubits[direction]
        )

        for q in reversed(zero_controls):
            qc.x(q)


# ============================================================
# 7. SIMULATORE AER
# ============================================================

def _simula_aer(
    qc: QuantumCircuit,
    method: str = "statevector"
) -> Statevector:

    valid_methods = {
        "statevector",
        "matrix_product_state"
    }

    if method not in valid_methods:
        raise ValueError(
            f"Metodo Aer non valido: {method}"
        )

    #print("[AER] Inizializzazione...", flush=True)

    simulator = AerSimulator(
        method=method,
        device="CPU",
        max_parallel_threads=1
    )

    circuit = qc.copy()

    # Decomposizione delle operazioni composite.
    #print("[AER] Decomposizione circuito...", flush=True)

    circuit = circuit.decompose(reps=10)

    #print("[AER] Operazioni dopo decomposizione:", circuit.count_ops(), flush=True)

    # Transpilation usando il target nativo di Aer.
    #print("[AER] Transpilation...", flush=True)

    transpiled_circuit = transpile(
        circuit,
        simulator,
        optimization_level=0
    )

    #print("[AER] Operazioni transpiled:", transpiled_circuit.count_ops(), flush=True)

    # Salvataggio dello stato dopo la transpilation.
    transpiled_circuit.save_statevector()

    #print("[AER] Avvio simulazione...", flush=True)

    result = simulator.run(
        transpiled_circuit,
        shots=1
    ).result()

    if not result.success:
        raise RuntimeError(
            f"Errore AerSimulator: {result.status}"
        )

    #print("[AER] Simulazione completata.", flush=True)

    statevector = result.get_statevector(
        transpiled_circuit
    )

    return Statevector(
        np.asarray(statevector)
    )
# ============================================================
# 8. SELEZIONE SIMULATORE
# ============================================================

def _simula(
    qc: QuantumCircuit,
    simulator: str,
    aer_method: str
) -> Statevector:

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
            "Usare 'aer' oppure 'statevector'."
        )


# ============================================================
# 9. PROBABILITA' SOLUZIONI
# ============================================================

def _probabilita_soluzioni(
    state: Statevector,
    n_vars: int,
    solutions: Sequence[int]
) -> float:

    if not solutions:
        return 0.0

    probabilities = state.probabilities()

    position_mask = (
        (1 << n_vars) - 1
    )

    solution_set = set(solutions)

    return float(
        sum(
            prob
            for basis, prob in enumerate(probabilities)
            if (
                basis & position_mask
            ) in solution_set
        )
    )


# ============================================================
# 10. RICOSTRUZIONE CIRCUITO
# ============================================================

def _circuit_at_iteration(
    n_vars: int,
    n_coin_qubits: int,
    coin_state: np.ndarray,
    solutions: Sequence[int],
    iterations: int
) -> QuantumCircuit:

    qc = _prepara_stato(
        n_vars,
        coin_state
    )

    for _ in range(iterations):

        _applica_coin_marcata_skw(
            qc,
            n_vars,
            n_coin_qubits,
            solutions,
            coin_state
        )

        _applica_shift(
            qc,
            n_vars
        )

    return qc


# ============================================================
# 11. ALGORITMO PRINCIPALE SKW + AER
# ============================================================

def run_skw(
    dimacs: str,
    simulator: str = "aer",
    aer_method: str = "statevector"
) -> Dict[str, object]:

    n_vars, n_clauses, clauses = (
        _parse_dimacs(dimacs)
    )

    n_vertices = 1 << n_vars

    solutions = _soluzioni(
        n_vars,
        clauses
    )

    n_solutions = len(solutions)

    _, coin_state = _grover_coin(
        n_vars
    )

    n_coin_qubits = int(
        round(math.log2(len(coin_state)))
    )

    qc = _prepara_stato(
        n_vars,
        coin_state
    )

    # Stima delle iterazioni.

    if (
        n_solutions == 0
        or n_solutions == n_vertices
    ):

        max_iter = 0

    else:

        t_scale = (
            (math.pi / 2)
            * math.sqrt(
                n_vertices /
                (2 * max(1, n_solutions))
            )
        )

        max_iter = max(
            1,
            math.ceil(1.5 * t_scale)
        )

    history: List[float] = []

    best_iteration = 0
    best_probability = -1.0

    # Evoluzione quantistica.

    for t in range(max_iter + 1):

        state = _simula(
            qc,
            simulator,
            aer_method
        )

        probability = _probabilita_soluzioni(
            state,
            n_vars,
            solutions
        )

        history.append(
            probability
        )

        if probability > best_probability:

            best_probability = probability
            best_iteration = t

        if t < max_iter:

            _applica_coin_marcata_skw(
                qc,
                n_vars,
                n_coin_qubits,
                solutions,
                coin_state
            )

            _applica_shift(
                qc,
                n_vars
            )

    # Conversione assegnamenti.

    def as_bitstring(value: int) -> str:

        return "".join(
            str((value >> i) & 1)
            for i in range(n_vars)
        )

    best_assignment = None

    probability_by_solution = {}

    if solutions:

        best_circuit = _circuit_at_iteration(
            n_vars,
            n_coin_qubits,
            coin_state,
            solutions,
            best_iteration
        )

        best_state = _simula(
            best_circuit,
            simulator,
            aer_method
        )

        best_probabilities = (
            best_state.probabilities()
        )

        position_mask = n_vertices - 1

        probability_by_solution = {

            x: float(
                sum(
                    prob
                    for basis, prob in enumerate(
                        best_probabilities
                    )
                    if (
                        basis & position_mask
                    ) == x
                )
            )

            for x in solutions
        }

        best_assignment = as_bitstring(
            max(
                solutions,
                key=probability_by_solution.get
            )
        )

    return {

        "simulator": simulator,

        "aer_method": (
            aer_method
            if simulator == "aer"
            else None
        ),

        "n_variables": n_vars,

        "n_clauses": n_clauses,

        "n_vertices": n_vertices,

        "n_coin_qubits": n_coin_qubits,

        "n_solutions": n_solutions,

        "solution_assignments": [
            as_bitstring(x)
            for x in solutions
        ],

        "estimated_max_iteration": max_iter,

        "best_iteration": best_iteration,

        "success_probability": max(
            0.0,
            best_probability
        ),

        "best_assignment": best_assignment,

        "solution_probabilities": {
            as_bitstring(x): probability
            for x, probability
            in probability_by_solution.items()
        },

        "history": history,

        "warning": (
            "Simulazione esponenziale: "
            "adatta principalmente a istanze piccole."
            if n_vars >= 20
            else None
        )
    }


def _circuit_at_miter_iteration(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    n_vars: int,
    n_coin_qubits: int,
    coin_state: np.ndarray,
    n_miter_ancillas: int,
    iterations: int,
) -> QuantumCircuit:
    qc = _prepara_stato_miter(n_vars, coin_state, n_miter_ancillas)
    for _ in range(iterations):
        _applica_coin_marcata_skw_miter(
            qc,
            good,
            faulty,
            n_vars,
            n_coin_qubits,
            n_miter_ancillas,
            coin_state,
        )
        _applica_shift(qc, n_vars)
    return qc


def run_skw_miter(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    solution_assignments: Optional[Sequence[int]],
    simulator: str = "aer",
    aer_method: str = "statevector",
    exact_search: bool = False,
) -> Dict[str, object]:
    """Run SKW on a reversible miter, optionally using known solutions.

    ``exact_search`` returns an explicit unsupported result when exact
    phase-matching cannot be established for the marked-vertex geometry.
    """

    n_vars = len(good.inputs)
    n_vertices = 1 << n_vars
    n_miter_ancillas = required_miter_ancillas(good, faulty)

    _, coin_state = _grover_coin(n_vars)
    n_coin_qubits = int(round(math.log2(len(coin_state))))
    if exact_search:
        return {
            "oracle": "miter",
            "simulator": simulator,
            "aer_method": aer_method if simulator == "aer" else None,
            "n_variables": n_vars,
            "n_outputs": len(good.outputs),
            "n_vertices": n_vertices,
            "n_coin_qubits": n_coin_qubits,
            "n_miter_ancillas": n_miter_ancillas,
            "n_solutions": None,
            "solution_assignments": None,
            "best_iteration": None,
            "sampled_iteration": None,
            "iteration_strategy": "exactness_not_proven",
            "iteration_interval": None,
            "search_attempts": 0,
            "max_search_attempts": 0,
            "search_status": "not_proven",
            "success_probability": None,
            "simulated_success_probability": None,
            "best_assignment": None,
            "detected_assignment": None,
            "sampled_assignment": None,
            "sample_detected": False,
            "neighbor_detected": False,
            "solution_probabilities": {},
            "history": [],
            "exact_metrics": {
                "theoretical_success_probability": None,
                "conditional_theoretical_success_probability": None,
                "simulated_success_probability": None,
                "iterations": 0,
                "oracle_queries": 0,
                "gate_count": 0,
                "circuit_depth": 0,
                "total_circuit_depth": 0,
                "n_qubits": n_vars + n_coin_qubits + n_miter_ancillas,
                "simulation_seconds": 0.0,
            },
            "warning": (
                "Esattezza SKW non dimostrata per questa configurazione. "
                "La dinamica ha più settori spettrali e dipende dalla "
                "geometria dei vertici marcati; non viene dichiarata "
                "probabilità unitaria."
            ),
        }

    if solution_assignments is None:
        def sample(iterations: int) -> int:
            return sample_input_assignment(
                _simula(
                    _circuit_at_miter_iteration(
                        good,
                        faulty,
                        n_vars,
                        n_coin_qubits,
                        coin_state,
                        n_miter_ancillas,
                        iterations,
                    ),
                    simulator,
                    aer_method,
                ),
                n_vars,
            )

        def verify(assignment: int) -> Optional[int]:
            if evaluate_miter_assignment(good, faulty, assignment):
                return assignment
            for bit in range(n_vars):
                neighbor = assignment ^ (1 << bit)
                if evaluate_miter_assignment(good, faulty, neighbor):
                    return neighbor
            return None

        maximum_interval = max(
            1,
            math.ceil((math.pi / 2) * math.sqrt(n_vertices / 2)),
        )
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
            sampled_text = "".join(
                str((sampled_assignment >> bit) & 1)
                for bit in range(n_vars)
            )
            return {
                "oracle": "miter",
                "simulator": simulator,
                "aer_method": aer_method if simulator == "aer" else None,
                "n_variables": n_vars,
                "n_outputs": len(good.outputs),
                "n_vertices": n_vertices,
                "n_coin_qubits": n_coin_qubits,
                "n_miter_ancillas": n_miter_ancillas,
                "n_solutions": None,
                "solution_assignments": None,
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
                "neighbor_detected": False,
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
            "n_vertices": n_vertices,
            "n_coin_qubits": n_coin_qubits,
            "n_miter_ancillas": n_miter_ancillas,
            "n_solutions": None,
            "solution_assignments": None,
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
            "neighbor_detected": sampled_assignment != detected_assignment,
            "solution_probabilities": {},
            "history": [],
            "warning": (
                "Simulazione esponenziale: "
                "adatta principalmente a istanze piccole."
                if n_vars >= 20
                else None
            ),
        }

    solutions = validate_miter_solutions(good, faulty, solution_assignments)
    n_solutions = len(solutions)

    qc = _prepara_stato_miter(n_vars, coin_state, n_miter_ancillas)

    if n_solutions == 0 or n_solutions == n_vertices:
        max_iter = 0
    else:
        t_scale = (math.pi / 2) * math.sqrt(
            n_vertices / (2 * max(1, n_solutions))
        )
        max_iter = max(1, math.ceil(1.5 * t_scale))

    history: List[float] = []
    best_iteration = 0
    best_probability = -1.0

    for iteration in range(max_iter + 1):
        state = _simula(qc, simulator, aer_method)
        probability = _probabilita_soluzioni(state, n_vars, solutions)
        history.append(probability)

        if probability > best_probability:
            best_probability = probability
            best_iteration = iteration

        if iteration < max_iter:
            _applica_coin_marcata_skw_miter(
                qc,
                good,
                faulty,
                n_vars,
                n_coin_qubits,
                n_miter_ancillas,
                coin_state,
            )
            _applica_shift(qc, n_vars)

    def as_bitstring(value: int) -> str:
        return "".join(str((value >> bit) & 1) for bit in range(n_vars))

    best_assignment = None
    probability_by_solution: Dict[int, float] = {}
    if solutions:
        best_state = _simula(
            _circuit_at_miter_iteration(
                good,
                faulty,
                n_vars,
                n_coin_qubits,
                coin_state,
                n_miter_ancillas,
                best_iteration,
            ),
            simulator,
            aer_method,
        )
        probabilities = best_state.probabilities()
        position_mask = n_vertices - 1
        probability_by_solution = {
            assignment: float(
                sum(
                    probability
                    for basis, probability in enumerate(probabilities)
                    if (basis & position_mask) == assignment
                )
            )
            for assignment in solutions
        }
        best_assignment = as_bitstring(
            max(solutions, key=probability_by_solution.get)
        )

    return {
        "oracle": "miter",
        "simulator": simulator,
        "aer_method": aer_method if simulator == "aer" else None,
        "n_variables": n_vars,
        "n_outputs": len(good.outputs),
        "n_vertices": n_vertices,
        "n_coin_qubits": n_coin_qubits,
        "n_miter_ancillas": n_miter_ancillas,
        "n_solutions": n_solutions,
        "solution_assignments": [as_bitstring(x) for x in solutions],
        "estimated_max_iteration": max_iter,
        "best_iteration": best_iteration,
        "success_probability": max(0.0, best_probability),
        "best_assignment": best_assignment,
        "solution_probabilities": {
            as_bitstring(assignment): probability
            for assignment, probability in probability_by_solution.items()
        },
        "history": history,
        "warning": (
            "La simulazione statevector e' esponenziale ed e' adatta solo a istanze piccole."
            if n_vars >= 20
            else None
        ),
    }


def _skw_reference(
    n_vars: int,
    solutions: Sequence[int],
    iterations: int
) -> np.ndarray:
    """
    Evoluzione SKW indipendente dal circuito Qiskit.

    Applica direttamente:
        1. Coin marcata C'
        2. Shift S

    Convenzione degli indici:
        basis = position + coin * position_dim
    """

    position_dim = 1 << n_vars

    n_coin_qubits = max(
        1,
        math.ceil(math.log2(n_vars))
    )

    coin_dim = 1 << n_coin_qubits

    grover, _ = _grover_coin(n_vars)

    solution_set = set(solutions)

    # Stato iniziale.
    state = np.zeros(
        coin_dim * position_dim,
        dtype=complex
    )

    amplitude = 1 / math.sqrt(
        position_dim * n_vars
    )

    for x in range(position_dim):
        for d in range(n_vars):

            index = x + d * position_dim

            state[index] = amplitude

    # Evoluzione.
    for _ in range(iterations):

        state_matrix = state.reshape(
            coin_dim,
            position_dim
        )

        coin_state = np.zeros_like(
            state_matrix
        )

        # Coin marcata.
        for x in range(position_dim):

            current_coin = state_matrix[:, x]

            if x in solution_set:

                coin_state[:, x] = -current_coin

            else:

                coin_state[:, x] = (
                    grover @ current_coin
                )

        # Shift dell'ipercubo.
        shifted_state = np.zeros_like(state)

        for d in range(n_vars):

            for x in range(position_dim):

                new_position = x ^ (1 << d)

                old_index = (
                    x + d * position_dim
                )

                new_index = (
                    new_position + d * position_dim
                )

                shifted_state[new_index] = (
                    coin_state[d, x]
                )

        # Gli stati coin non validi rimangono invariati.
        for d in range(n_vars, coin_dim):

            start = d * position_dim
            end = (d + 1) * position_dim

            shifted_state[start:end] = (
                coin_state[d, :]
            )

        state = shifted_state

    return state


def validate_skw(
    n_vars: int,
    solutions: Sequence[int],
    max_iterations: int = 5,
    tolerance: float = 1e-10
) -> Dict[str, object]:
    """
    Confronta il circuito Qiskit con il modello
    matematico indipendente SKW.
    """

    n_coin_qubits = max(
        1,
        math.ceil(math.log2(n_vars))
    )

    _, coin_state = _grover_coin(n_vars)

    results = []

    for t in range(max_iterations + 1):

        circuit = _circuit_at_iteration(
            n_vars,
            n_coin_qubits,
            coin_state,
            solutions,
            t
        )

        qiskit_state = Statevector.from_instruction(
            circuit
        ).data

        reference_state = _skw_reference(
            n_vars,
            solutions,
            t
        )

        max_error = float(
            np.max(
                np.abs(
                    qiskit_state - reference_state
                )
            )
        )

        results.append({
            "iteration": t,
            "max_error": max_error,
            "passed": max_error < tolerance
        })

    return {
        "validation": all(
            item["passed"] for item in results
        ),
        "results": results
    }


# ============================================================
# 12. ESEMPIO CNF DIMACS
# ============================================================

def example_cnf_dimacs() -> str:

    return """c Esempio SAT con soluzione unica: x1=1, x2=0, x3=1
p cnf 3 3
1 0
-2 0
3 0
"""


# ============================================================
# 13. MAIN
# ============================================================

if __name__ == "__main__":

    print("\n===== SKW QUANTUM WALK + AER =====\n")

    result = run_skw(
        example_cnf_dimacs(),
        simulator="statevector"
    )

    
    print("\n===== VALIDAZIONE MATEMATICA SKW =====\n")

    n_vars, _, clauses = _parse_dimacs(
        example_cnf_dimacs()
    )

    solutions = _soluzioni(
        n_vars,
        clauses
    )

    validation = validate_skw(
        n_vars=n_vars,
        solutions=solutions,
        max_iterations=5
    )

    print("Validazione superata:", validation["validation"])

    for item in validation["results"]:
        print(
            f"Iterazione {item['iteration']}: "
            f"errore={item['max_error']:.3e}, "
            f"passed={item['passed']}"
        )


    for key, value in result.items():

        print(f"{key}: {value}")

    print("\n===== CONFRONTO SIMULATORI =====\n")

    result_statevector = run_skw(
        example_cnf_dimacs(),
        simulator="statevector"
    )

    result_aer = run_skw(
        example_cnf_dimacs(),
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
