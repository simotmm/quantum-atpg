from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Iterable

import numpy as np


@dataclass(frozen=True)
class SecularRoot:
    phase: float
    marked_uniform_overlap: float


def _validated_solutions(
    n_variables: int,
    solution_assignments: Iterable[int],
) -> tuple[int, ...]:
    if not isinstance(n_variables, int) or isinstance(n_variables, bool):
        raise TypeError("n_variables deve essere un intero.")
    if n_variables < 1:
        raise ValueError("n_variables deve essere positivo.")
    n_positions = 1 << n_variables
    assignments = tuple(solution_assignments)
    if any(
        not isinstance(value, int)
        or isinstance(value, bool)
        or value < 0
        or value >= n_positions
        for value in assignments
    ):
        raise ValueError(
            f"Ogni assegnamento deve appartenere all'intervallo "
            f"[0, {n_positions - 1}]."
        )
    return tuple(sorted(set(assignments)))


def simulate_skw(
    n_variables: int,
    solution_assignments: Iterable[int],
    steps: int,
) -> list[float]:
    """Simulate the coined SKW walk using a classical marked-position oracle."""

    if not isinstance(steps, int) or isinstance(steps, bool):
        raise TypeError("steps deve essere un intero.")
    if steps < 0:
        raise ValueError("steps deve essere non negativo.")

    solutions = _validated_solutions(n_variables, solution_assignments)
    n_positions = 1 << n_variables

    marked = np.zeros(n_positions, dtype=bool)
    if solutions:
        marked[list(solutions)] = True

    state = np.full(
        (n_positions, n_variables),
        1 / math.sqrt(n_positions * n_variables),
        dtype=np.complex128,
    )
    probabilities = []
    positions = np.arange(n_positions)

    for _ in range(steps + 1):
        probabilities.append(
            float(np.sum(np.abs(state[marked, :]) ** 2).real)
        )

        coin_mean = np.mean(state, axis=1, keepdims=True)
        coin_state = 2 * coin_mean - state
        coin_state[marked, :] = -state[marked, :]

        shifted = np.empty_like(state)
        for direction in range(n_variables):
            shifted[positions ^ (1 << direction), direction] = (
                coin_state[:, direction]
            )
        state = shifted

    return probabilities


def _spectral_data(
    n_variables: int,
    solutions: tuple[int, ...],
) -> tuple[np.ndarray, np.ndarray]:
    n_positions = 1 << n_variables
    n_solutions = len(solutions)
    coin = np.full(n_variables, 1 / math.sqrt(n_variables))
    grover_coin = (
        2 / n_variables * np.ones((n_variables, n_variables))
        - np.eye(n_variables)
    )

    spectral_phases: list[float] = []
    spectral_vectors: list[np.ndarray] = []

    for fourier_index in range(n_positions):
        signs = np.array(
            [
                -1.0 if (fourier_index >> direction) & 1 else 1.0
                for direction in range(n_variables)
            ]
        )
        free_walk_block = signs[:, None] * grover_coin
        eigenvalues, eigenvectors = np.linalg.eig(free_walk_block)
        remaining = set(range(n_variables))
        while remaining:
            eigen_index = min(remaining)
            degenerate = {
                index
                for index in remaining
                if abs(eigenvalues[index] - eigenvalues[eigen_index]) < 1e-9
            }
            indices = sorted(degenerate)
            orthonormal, _ = np.linalg.qr(eigenvectors[:, indices])
            eigenvectors[:, indices] = orthonormal
            remaining.difference_update(degenerate)
        position_phases = np.array(
            [
                -1.0 if (fourier_index & solution).bit_count() & 1 else 1.0
                for solution in solutions
            ]
        )

        for eigen_index, eigenvalue in enumerate(eigenvalues):
            coin_overlap = np.vdot(eigenvectors[:, eigen_index], coin)
            spectral_phases.append(float(np.angle(eigenvalue)))
            spectral_vectors.append(
                coin_overlap
                * position_phases
                / math.sqrt(n_positions)
            )

    return (
        np.asarray(spectral_phases, dtype=float),
        np.asarray(spectral_vectors, dtype=np.complex128).reshape(
            -1, n_solutions
        ),
    )


def _secular_matrix(
    omega: float,
    phases: np.ndarray,
    vectors: np.ndarray,
) -> np.ndarray:
    cotangents = 1.0 / np.tan((omega - phases) / 2)
    matrix = vectors.conj().T @ (cotangents[:, None] * vectors)
    return (matrix + matrix.conj().T) / 2


def _unique_poles(phases: np.ndarray) -> list[float]:
    poles = [-math.pi]
    for phase in sorted(float(value) for value in phases):
        if phase <= -math.pi + 1e-8 or phase >= math.pi - 1e-8:
            continue
        if phase - poles[-1] > 1e-8:
            poles.append(phase)
    poles.append(math.pi)
    return poles


def _find_secular_roots(
    phases: np.ndarray,
    vectors: np.ndarray,
) -> list[SecularRoot]:
    n_solutions = vectors.shape[1]
    roots: list[float] = []
    poles = _unique_poles(phases)

    for interval_start, interval_end in zip(
        poles,
        poles[1:],
    ):
        width = interval_end - interval_start
        epsilon = min(1e-7, width * 1e-5)
        left = interval_start + epsilon
        right = interval_end - epsilon
        left_values = np.linalg.eigvalsh(
            _secular_matrix(left, phases, vectors)
        )
        right_values = np.linalg.eigvalsh(
            _secular_matrix(right, phases, vectors)
        )

        for eigen_index in range(n_solutions):
            if not (
                left_values[eigen_index] > 1e-10
                and right_values[eigen_index] < -1e-10
            ):
                continue

            low = left
            high = right
            for _ in range(55):
                middle = (low + high) / 2
                value = np.linalg.eigvalsh(
                    _secular_matrix(middle, phases, vectors)
                )[eigen_index]
                if value > 0:
                    low = middle
                else:
                    high = middle
            roots.append((low + high) / 2)

    roots.sort()
    unique_roots: list[float] = []
    for root in roots:
        if not unique_roots or abs(root - unique_roots[-1]) > 1e-7:
            unique_roots.append(root)

    result = []
    uniform_marked_state = np.full(
        n_solutions, 1 / math.sqrt(n_solutions), dtype=np.complex128
    )
    for root in unique_roots:
        matrix = _secular_matrix(root, phases, vectors)
        eigenvalues, eigenvectors = np.linalg.eigh(matrix)
        null_vector = eigenvectors[:, int(np.argmin(np.abs(eigenvalues)))]
        result.append(
            SecularRoot(
                phase=root,
                marked_uniform_overlap=float(
                    abs(np.vdot(uniform_marked_state, null_vector)) ** 2
                ),
            )
        )
    return result


def secular_prediction(
    n_variables: int,
    solution_assignments: Iterable[int],
    max_marked_solutions: int = 64,
) -> dict[str, object]:
    """Solve the rank-K secular equation for the SKW marked-position set."""

    if (
        not isinstance(max_marked_solutions, int)
        or isinstance(max_marked_solutions, bool)
    ):
        raise TypeError("max_marked_solutions deve essere un intero.")
    if max_marked_solutions < 1:
        raise ValueError("max_marked_solutions deve essere positivo.")
    solutions = _validated_solutions(n_variables, solution_assignments)
    n_positions = 1 << n_variables
    n_solutions = len(solutions)
    if n_solutions == 0:
        return {"status": "no_solutions", "roots": []}
    if n_solutions == n_positions:
        return {
            "status": "all_positions_marked",
            "roots": [],
            "predicted_iterations": 0,
            "predicted_success_probability": 1.0,
            "effective_lambda": 1.0,
        }
    if n_solutions > max_marked_solutions:
        return {
            "status": "solution_count_limit",
            "roots": [],
            "max_marked_solutions": max_marked_solutions,
        }

    phases, vectors = _spectral_data(n_variables, solutions)
    roots = _find_secular_roots(phases, vectors)
    positive_roots = [
        root
        for root in roots
        if (
            1e-8 < root.phase < math.pi
            and root.marked_uniform_overlap > 1e-10
        )
    ]
    if not positive_roots:
        return {"status": "no_positive_root", "roots": []}

    first_root = min(positive_roots, key=lambda root: root.phase)
    omega = first_root.phase
    effective_lambda = (
        4 * n_solutions / (n_positions * omega * omega)
    )
    return {
        "status": "solved",
        "roots": [
            {
                "phase": root.phase,
                "marked_uniform_overlap": root.marked_uniform_overlap,
            }
            for root in roots
        ],
        "first_positive_phase": omega,
        "predicted_iterations": max(
            0, int(round(math.pi / (2 * omega)))
        ),
        "effective_lambda": effective_lambda,
        "predicted_success_probability": 1 / effective_lambda,
        "prediction_note": (
            "Il tempo usa la prima fase positiva; la probabilita' e' "
            "l'approssimazione di primo ordine p ~= 1/Lambda."
        ),
    }


def analyze_skw(
    n_variables: int,
    solution_assignments: Iterable[int],
    max_marked_solutions: int = 64,
    max_steps: int = 1000,
) -> dict[str, object]:
    if not isinstance(max_steps, int) or isinstance(max_steps, bool):
        raise TypeError("max_steps deve essere un intero.")
    if max_steps < 0:
        raise ValueError("max_steps deve essere non negativo.")
    solutions = _validated_solutions(n_variables, solution_assignments)
    prediction = secular_prediction(
        n_variables,
        solutions,
        max_marked_solutions=max_marked_solutions,
    )
    if not solutions:
        return {
            "secular_prediction": prediction,
            "simulation": {
                "steps_simulated": 0,
                "best_iteration_in_window": 0,
                "best_success_probability_in_window": 0.0,
                "success_probability_at_predicted_iteration": None,
            },
        }
    predicted_iterations = prediction.get("predicted_iterations")
    if isinstance(predicted_iterations, int):
        requested_horizon = max(10, 2 * predicted_iterations)
    else:
        requested_horizon = max_steps
    horizon = min(max_steps, requested_horizon)

    probabilities = simulate_skw(
        n_variables,
        solutions,
        horizon,
    )
    best_iteration = int(np.argmax(probabilities))
    at_prediction = (
        probabilities[predicted_iterations]
        if isinstance(predicted_iterations, int)
        and predicted_iterations <= horizon
        else None
    )

    return {
        "secular_prediction": prediction,
        "simulation": {
            "steps_simulated": horizon,
            "best_iteration_in_window": best_iteration,
            "best_success_probability_in_window": probabilities[best_iteration],
            "success_probability_at_predicted_iteration": at_prediction,
        },
    }
