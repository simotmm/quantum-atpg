from __future__ import annotations

import math
from typing import Iterable

import numpy as np

from miter_oracle import (
    BooleanCircuit,
    evaluate_miter_output_mismatches,
)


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
        raise ValueError("Assegnamento fuori dallo spazio di ricerca.")
    return tuple(sorted(set(assignments)))


def _normalized_state(weights: np.ndarray) -> np.ndarray:
    if np.any(~np.isfinite(weights)) or np.any(weights < 0):
        raise ValueError("I pesi della moneta devono essere finiti e non negativi.")
    total = float(np.sum(weights))
    if total <= 0:
        raise ValueError("La moneta deve avere almeno una direzione con peso positivo.")
    return np.sqrt(weights / total)


def lackadaisical_coin_state(
    n_variables: int,
    loop_weight: float = 1.0,
) -> np.ndarray:
    if n_variables < 1:
        raise ValueError("n_variables deve essere positivo.")
    if not math.isfinite(loop_weight) or loop_weight <= 0:
        raise ValueError("loop_weight deve essere finito e positivo.")
    return _normalized_state(
        np.array([1.0] * n_variables + [loop_weight], dtype=float)
    )


def _scoap_wire_costs(
    circuit: BooleanCircuit,
) -> tuple[dict[str, float], dict[str, float], dict[str, float]]:
    cc0: dict[str, float] = {
        wire: 1.0 for wire in circuit.inputs
    }
    cc1: dict[str, float] = {
        wire: 1.0 for wire in circuit.inputs
    }

    for gate in circuit.gates:
        op = gate.op
        inputs = gate.inputs
        if op == "CONST0":
            zero_cost, one_cost = 0.0, math.inf
        elif op == "CONST1":
            zero_cost, one_cost = math.inf, 0.0
        elif op in ("BUF", "NOT"):
            source = inputs[0]
            if op == "BUF":
                zero_cost = 1 + cc0[source]
                one_cost = 1 + cc1[source]
            else:
                zero_cost = 1 + cc1[source]
                one_cost = 1 + cc0[source]
        elif op in ("AND", "NAND"):
            all_one = 1 + sum(cc1[wire] for wire in inputs)
            any_zero = 1 + min(cc0[wire] for wire in inputs)
            zero_cost, one_cost = (
                (all_one, any_zero) if op == "NAND" else (any_zero, all_one)
            )
        elif op in ("OR", "NOR"):
            all_zero = 1 + sum(cc0[wire] for wire in inputs)
            any_one = 1 + min(cc1[wire] for wire in inputs)
            zero_cost, one_cost = (
                (any_one, all_zero) if op == "NOR" else (all_zero, any_one)
            )
        elif op in ("XOR", "XNOR"):
            parity_cost = [0.0, math.inf]
            for wire in inputs:
                parity_cost = [
                    min(
                        parity_cost[0] + cc0[wire],
                        parity_cost[1] + cc1[wire],
                    ),
                    min(
                        parity_cost[0] + cc1[wire],
                        parity_cost[1] + cc0[wire],
                    ),
                ]
            if op == "XOR":
                zero_cost, one_cost = (
                    1 + parity_cost[0],
                    1 + parity_cost[1],
                )
            else:
                zero_cost, one_cost = (
                    1 + parity_cost[1],
                    1 + parity_cost[0],
                )
        else:
            raise ValueError(f"Operazione logica non supportata: {op!r}.")
        cc0[gate.output] = zero_cost
        cc1[gate.output] = one_cost

    co = {wire: math.inf for wire in (*circuit.inputs, *(g.output for g in circuit.gates))}
    for output in circuit.outputs:
        co[output] = 0.0

    for gate in reversed(circuit.gates):
        output_cost = co[gate.output]
        if math.isinf(output_cost):
            continue
        for input_index, wire in enumerate(gate.inputs):
            side_cost = 0.0
            for side_index, side_wire in enumerate(gate.inputs):
                if side_index == input_index:
                    continue
                if gate.op in ("AND", "NAND"):
                    side_cost += cc1[side_wire]
                elif gate.op in ("OR", "NOR"):
                    side_cost += cc0[side_wire]
                elif gate.op in ("XOR", "XNOR"):
                    side_cost += min(cc0[side_wire], cc1[side_wire])
            co[wire] = min(co[wire], output_cost + 1 + side_cost)

    return cc0, cc1, co


def static_scoap_coin(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
) -> tuple[np.ndarray, list[dict[str, float | str]]]:
    if good.inputs != faulty.inputs:
        raise ValueError("I circuiti del miter devono condividere gli ingressi.")
    good_costs = _scoap_wire_costs(good)
    faulty_costs = _scoap_wire_costs(faulty)
    rows: list[dict[str, float | str]] = []
    difficulty: list[float] = []

    for wire in good.inputs:
        raw_metrics = {
            "cc0": (good_costs[0][wire], faulty_costs[0][wire]),
            "cc1": (good_costs[1][wire], faulty_costs[1][wire]),
            "co": (good_costs[2][wire], faulty_costs[2][wire]),
        }
        scores = [
            value
            for values in raw_metrics.values()
            for value in values
        ]
        finite_scores = [value for value in scores if math.isfinite(value)]
        if len(finite_scores) != len(scores):
            finite_max = max(finite_scores, default=1.0)
            scores = [
                value if math.isfinite(value) else finite_max + 1
                for value in scores
            ]
        mean_difficulty = float(sum(scores) / len(scores))
        difficulty.append(mean_difficulty)
        safe_metrics = {
            name: (
                scores[2 * metric_index],
                scores[2 * metric_index + 1],
            )
            for metric_index, name in enumerate(raw_metrics)
        }
        rows.append(
            {
                "input": wire,
                "cc0_mean": sum(safe_metrics["cc0"]) / 2,
                "cc1_mean": sum(safe_metrics["cc1"]) / 2,
                "co_mean": sum(safe_metrics["co"]) / 2,
                "difficulty": mean_difficulty,
            }
        )

    weights = 1 / (1 + np.asarray(difficulty, dtype=float))
    return _normalized_state(weights), rows


def guided_coin_states(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    n_variables: int,
    solution_assignments: Iterable[int],
) -> tuple[np.ndarray, dict[str, object]]:
    solutions = _validated_solutions(n_variables, solution_assignments)
    if len(good.inputs) != n_variables or good.inputs != faulty.inputs:
        raise ValueError("Le variabili del miter non corrispondono al cono.")

    n_positions = 1 << n_variables
    mismatches = np.empty(n_positions, dtype=np.int64)
    for assignment in range(n_positions):
        mismatches[assignment] = sum(
            evaluate_miter_output_mismatches(good, faulty, assignment)
        )

    weights = np.ones((n_positions, n_variables), dtype=float)
    marked = set(solutions)
    for assignment in range(n_positions):
        if assignment not in marked:
            current_mismatches = mismatches[assignment]
            for direction in range(n_variables):
                neighbor_mismatches = mismatches[
                    assignment ^ (1 << direction)
                ]
                weights[assignment, direction] += max(
                    0,
                    int(neighbor_mismatches - current_mismatches),
                )
        weights[assignment] /= np.sum(weights[assignment])

    coin_states = np.sqrt(weights)
    return coin_states, {
        "guidance_signal": "number_of_good_faulty_output_mismatches",
        "coin_weight_rule": (
            "q_d(x)=1+max(0,m(x xor e_d)-m(x)); normalized as "
            "coin amplitude sqrt(q_d/sum(q))."
        ),
        "mismatch_count_min": int(np.min(mismatches)),
        "mismatch_count_max": int(np.max(mismatches)),
    }


def simulate_coin_walk(
    n_variables: int,
    solution_assignments: Iterable[int],
    steps: int,
    coin_states: np.ndarray,
    initial_coin_state: np.ndarray | None = None,
    loop_direction: bool = False,
) -> list[float]:
    if not isinstance(steps, int) or isinstance(steps, bool) or steps < 0:
        raise ValueError("steps deve essere un intero non negativo.")
    solutions = _validated_solutions(n_variables, solution_assignments)
    n_positions = 1 << n_variables
    n_directions = n_variables + int(loop_direction)
    coins = np.asarray(coin_states, dtype=np.complex128)
    if coins.shape not in ((n_directions,), (n_positions, n_directions)):
        raise ValueError("Dimensione della moneta non coerente con il walk.")
    norms = np.sum(np.abs(coins) ** 2, axis=-1)
    if not np.allclose(norms, 1.0, atol=1e-10):
        raise ValueError("Ogni stato della moneta deve essere normalizzato.")
    if initial_coin_state is None:
        if coins.ndim == 1:
            initial = coins
        else:
            initial = np.full(
                n_directions,
                1 / math.sqrt(n_directions),
                dtype=np.complex128,
            )
    else:
        initial = np.asarray(initial_coin_state, dtype=np.complex128)
    if initial.shape != (n_directions,) or not np.isclose(
        np.vdot(initial, initial).real,
        1.0,
        atol=1e-10,
    ):
        raise ValueError("Lo stato iniziale della moneta deve essere normalizzato.")

    marked = np.zeros(n_positions, dtype=bool)
    if solutions:
        marked[list(solutions)] = True
    state = np.broadcast_to(
        initial / math.sqrt(n_positions),
        (n_positions, n_directions),
    ).copy()
    positions = np.arange(n_positions)
    probabilities: list[float] = []

    for _ in range(steps + 1):
        probabilities.append(
            float(np.sum(np.abs(state[marked, :]) ** 2).real)
        )
        coin_at_position = (
            coins
            if coins.ndim == 2
            else np.broadcast_to(coins, (n_positions, n_directions))
        )
        overlap = np.sum(
            np.conjugate(coin_at_position) * state,
            axis=1,
        )
        coin_output = (
            2 * overlap[:, None] * coin_at_position - state
        )
        coin_output[marked, :] = -state[marked, :]

        shifted = np.empty_like(state)
        for direction in range(n_variables):
            shifted[positions ^ (1 << direction), direction] = (
                coin_output[:, direction]
            )
        if loop_direction:
            shifted[:, -1] = coin_output[:, -1]
        state = shifted

    return probabilities
