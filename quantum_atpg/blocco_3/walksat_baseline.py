from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Sequence

from miter_oracle import (
    BooleanCircuit,
    evaluate_miter_output_mismatches,
)


@dataclass(frozen=True)
class CNFFormula:
    clauses: tuple[tuple[int, ...], ...]
    n_variables: int
    input_variables: tuple[int, ...]


class _CNFBuilder:
    def __init__(self) -> None:
        self.n_variables = 0
        self.clauses: list[tuple[int, ...]] = []

    def new_variable(self) -> int:
        self.n_variables += 1
        return self.n_variables

    def add_clause(self, literals: Sequence[int]) -> None:
        if not literals:
            raise ValueError("La codifica CNF ha generato una clausola vuota.")
        self.clauses.append(tuple(literals))


def _encode_xor(
    builder: _CNFBuilder,
    left: int,
    right: int,
    output: int,
) -> None:
    for left_value in (0, 1):
        for right_value in (0, 1):
            output_value = left_value ^ right_value
            clause = [
                -left if left_value else left,
                -right if right_value else right,
                output if output_value else -output,
            ]
            builder.add_clause(clause)


def _encode_gate(
    builder: _CNFBuilder,
    op: str,
    inputs: tuple[int, ...],
    output: int,
) -> None:
    if op == "CONST0":
        builder.add_clause((-output,))
    elif op == "CONST1":
        builder.add_clause((output,))
    elif op == "BUF":
        source = inputs[0]
        builder.add_clause((-source, output))
        builder.add_clause((source, -output))
    elif op == "NOT":
        source = inputs[0]
        builder.add_clause((source, output))
        builder.add_clause((-source, -output))
    elif op == "AND":
        for source in inputs:
            builder.add_clause((-output, source))
        builder.add_clause((output, *(-source for source in inputs)))
    elif op == "NAND":
        for source in inputs:
            builder.add_clause((output, source))
        builder.add_clause((-output, *(-source for source in inputs)))
    elif op == "OR":
        for source in inputs:
            builder.add_clause((-source, output))
        builder.add_clause((-output, *inputs))
    elif op == "NOR":
        for source in inputs:
            builder.add_clause((-output, -source))
        builder.add_clause((output, *inputs))
    elif op in ("XOR", "XNOR"):
        if len(inputs) == 1:
            _encode_gate(
                builder,
                "BUF" if op == "XOR" else "NOT",
                inputs,
                output,
            )
            return
        accumulator = inputs[0]
        for index, source in enumerate(inputs[1:]):
            last = index == len(inputs) - 2
            target = output if last and op == "XOR" else builder.new_variable()
            _encode_xor(builder, accumulator, source, target)
            accumulator = target
        if op == "XNOR":
            builder.add_clause((accumulator, output))
            builder.add_clause((-accumulator, -output))
    else:
        raise ValueError(f"Operazione logica non supportata: {op!r}.")


def miter_to_cnf(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
) -> CNFFormula:
    if good.inputs != faulty.inputs:
        raise ValueError("I circuiti del miter devono condividere gli ingressi.")
    if len(good.outputs) != len(faulty.outputs):
        raise ValueError("I circuiti devono avere lo stesso numero di uscite.")

    builder = _CNFBuilder()
    input_variables = tuple(
        builder.new_variable()
        for _ in good.inputs
    )
    circuit_wires: list[dict[str, int]] = []

    for circuit in (good, faulty):
        wires = dict(zip(circuit.inputs, input_variables))
        for gate in circuit.gates:
            gate_inputs = tuple(wires[wire] for wire in gate.inputs)
            output = builder.new_variable()
            _encode_gate(builder, gate.op, gate_inputs, output)
            wires[gate.output] = output
        circuit_wires.append(wires)

    mismatch_variables: list[int] = []
    for good_output, faulty_output in zip(
        good.outputs,
        faulty.outputs,
    ):
        mismatch = builder.new_variable()
        _encode_xor(
            builder,
            circuit_wires[0][good_output],
            circuit_wires[1][faulty_output],
            mismatch,
        )
        mismatch_variables.append(mismatch)
    builder.add_clause(mismatch_variables)

    return CNFFormula(
        tuple(builder.clauses),
        builder.n_variables,
        input_variables,
    )


def _literal_satisfied(literal: int, assignment: list[bool]) -> bool:
    value = assignment[abs(literal) - 1]
    return value if literal > 0 else not value


def _satisfied_count_after_flip(
    clause: tuple[int, ...],
    assignment: list[bool],
    variable: int,
) -> int:
    assignment[variable] = not assignment[variable]
    count = sum(
        _literal_satisfied(literal, assignment)
        for literal in clause
    )
    assignment[variable] = not assignment[variable]
    return count


def run_miter_walksat(
    good: BooleanCircuit,
    faulty: BooleanCircuit,
    n_trials: int,
    max_flips: int,
    noise_probability: float,
    seed: int,
) -> dict[str, object]:
    if n_trials < 1:
        raise ValueError("n_trials deve essere positivo.")
    if max_flips < 0:
        raise ValueError("max_flips deve essere non negativo.")
    if not 0 <= noise_probability <= 1:
        raise ValueError("noise_probability deve essere tra 0 e 1.")

    formula = miter_to_cnf(good, faulty)
    rng = random.Random(seed)
    occurrences: list[list[int]] = [
        [] for _ in range(formula.n_variables)
    ]
    for clause_index, clause in enumerate(formula.clauses):
        for literal in clause:
            occurrences[abs(literal) - 1].append(clause_index)

    trial_flips: list[int | None] = []

    def detecting_input_assignment(assignment: list[bool]) -> bool:
        input_assignment = sum(
            int(assignment[variable - 1]) << index
            for index, variable in enumerate(formula.input_variables)
        )
        return any(
            evaluate_miter_output_mismatches(
                good,
                faulty,
                input_assignment,
            )
        )

    for _ in range(n_trials):
        assignment = [
            bool(rng.getrandbits(1))
            for _ in range(formula.n_variables)
        ]
        satisfaction_counts = [
            sum(
                _literal_satisfied(literal, assignment)
                for literal in clause
            )
            for clause in formula.clauses
        ]
        unsatisfied = {
            index
            for index, count in enumerate(satisfaction_counts)
            if count == 0
        }

        if not unsatisfied:
            if not detecting_input_assignment(assignment):
                raise RuntimeError(
                    "La soluzione WalkSAT iniziale non rileva il fault; "
                    "la codifica CNF del miter e' incoerente."
                )
            trial_flips.append(0)
            continue

        for flip in range(1, max_flips + 1):
            clause_index = rng.choice(sorted(unsatisfied))
            candidate_variables = sorted(
                {abs(literal) - 1 for literal in formula.clauses[clause_index]}
            )
            if rng.random() < noise_probability:
                selected = rng.choice(candidate_variables)
            else:
                flip_deltas: dict[int, int] = {}
                for variable in candidate_variables:
                    delta = 0
                    for affected in set(occurrences[variable]):
                        clause = formula.clauses[affected]
                        before = satisfaction_counts[affected]
                        after = _satisfied_count_after_flip(
                            clause,
                            assignment,
                            variable,
                        )
                        delta += int(after == 0) - int(before == 0)
                    flip_deltas[variable] = delta
                best_delta = min(flip_deltas.values())
                best_variables = [
                    variable
                    for variable, delta in flip_deltas.items()
                    if delta == best_delta
                ]
                selected = rng.choice(best_variables)

            assignment[selected] = not assignment[selected]
            for affected in set(occurrences[selected]):
                clause = formula.clauses[affected]
                satisfaction_counts[affected] = sum(
                    _literal_satisfied(literal, assignment)
                    for literal in clause
                )
                if satisfaction_counts[affected] == 0:
                    unsatisfied.add(affected)
                else:
                    unsatisfied.discard(affected)

            if not unsatisfied:
                if not detecting_input_assignment(assignment):
                    raise RuntimeError(
                        "La soluzione WalkSAT non rileva il fault; "
                        "la codifica CNF del miter e' incoerente."
                    )
                trial_flips.append(flip)
                break
        else:
            trial_flips.append(None)

    successful = [value for value in trial_flips if value is not None]
    return {
        "algorithm": "WalkSAT on Tseitin-encoded miter",
        "cnf_variables": formula.n_variables,
        "cnf_clauses": len(formula.clauses),
        "trials": n_trials,
        "max_flips_per_trial": max_flips,
        "noise_probability": noise_probability,
        "seed": seed,
        "success_rate": len(successful) / n_trials,
        "mean_flips_to_solution": (
            sum(successful) / len(successful)
            if successful
            else None
        ),
        "trial_flips": trial_flips,
    }
