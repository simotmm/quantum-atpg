import unittest
from unittest.mock import call, patch

from qiskit import QuantumCircuit
from qiskit.quantum_info import Statevector

from grover import (
    enumerate_miter_solutions_quantum,
    run_grover,
    run_grover_miter,
)
from miter_oracle import (
    BooleanCircuit,
    LogicGate,
    append_miter_phase_oracle,
    build_miter_cnf,
    enumerate_miter_solutions_by_exhaustive_oracle_queries,
    required_miter_ancillas,
    _search_unknown_k,
)
from qw_skw import run_skw, run_skw_miter


def _evaluate_values(circuit, assignment):
    values = dict(zip(circuit.inputs, assignment))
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
            raise AssertionError(gate.op)
        values[gate.output] = value
    return values


def _evaluate(circuit, assignment):
    values = _evaluate_values(circuit, assignment)
    return tuple(values[wire] for wire in circuit.outputs)


class MiterOracleTests(unittest.TestCase):
    def test_tseitin_cnf_projects_exactly_to_miter_detection(self):
        gates = (
            LogicGate("AND", ("a", "b"), "and"),
            LogicGate("NAND", ("a", "b"), "nand"),
            LogicGate("OR", ("a", "b"), "or"),
            LogicGate("NOR", ("a", "b"), "nor"),
            LogicGate("XOR", ("a", "b", "a"), "xor3"),
            LogicGate("XNOR", ("a", "b"), "xnor"),
            LogicGate("XNOR", ("a", "b", "a"), "xnor3"),
            LogicGate("BUF", ("a",), "buf"),
            LogicGate("NOT", ("b",), "not"),
            LogicGate("CONST0", (), "zero"),
            LogicGate("CONST1", (), "one"),
        )
        good = BooleanCircuit(
            ("a", "b"),
            gates,
            (
                "and", "nand", "or", "nor", "xor3", "xnor", "xnor3",
                "buf", "not", "zero", "one",
            ),
        )
        faulty = BooleanCircuit(
            ("a", "b"),
            gates,
            (
                "and", "nand", "or", "nor", "xor3", "xnor", "xnor3",
                "buf", "not", "zero", "one",
            ),
        )
        cnf = build_miter_cnf(good, faulty)

        for assignment in range(1 << len(good.inputs)):
            bits = tuple(
                (assignment >> bit) & 1
                for bit in range(len(good.inputs))
            )
            wire_values = _evaluate_values(
                BooleanCircuit(
                    cnf.input_symbols,
                    cnf.computation_gates,
                    tuple(
                        cnf.variable_symbols[variable_id - 1]
                        for variable_id in cnf.detection_clause
                    ),
                ),
                bits,
            )
            variable_values = {
                variable_id + 1: wire_values[symbol]
                for variable_id, symbol in enumerate(cnf.variable_symbols)
            }
            satisfied = [
                any(
                    variable_values[abs(literal)] == (literal > 0)
                    for literal in clause
                )
                for clause in cnf.clauses
            ]

            self.assertTrue(all(satisfied[:-1]))
            self.assertEqual(
                satisfied[-1],
                _evaluate(good, bits) != _evaluate(faulty, bits),
            )

    def test_exhaustive_oracle_queries_return_only_unexcluded_solutions(self):
        good = BooleanCircuit(
            ("a", "b"),
            (LogicGate("OR", ("a", "b"), "y"),),
            ("y",),
        )
        faulty = BooleanCircuit(
            ("a", "b"),
            (LogicGate("CONST0", (), "zero"),),
            ("zero",),
        )

        solutions, queries = enumerate_miter_solutions_by_exhaustive_oracle_queries(
            good,
            faulty,
            excluded_assignments=(1,),
        )

        self.assertEqual(solutions, (2, 3))
        self.assertEqual(queries, 3)

    def test_quantum_enumerator_returns_complete_solution_set(self):
        good = BooleanCircuit(
            ("a", "b"),
            (LogicGate("OR", ("a", "b"), "y"),),
            ("y",),
        )
        faulty = BooleanCircuit(
            ("a", "b"),
            (LogicGate("CONST0", (), "zero"),),
            ("zero",),
        )
        undetectable = BooleanCircuit(
            ("a", "b"),
            (LogicGate("OR", ("a", "b"), "y"),),
            ("y",),
        )

        result = enumerate_miter_solutions_quantum(
            good,
            faulty,
            simulator="statevector",
        )
        empty_result = enumerate_miter_solutions_quantum(
            good,
            undetectable,
            simulator="statevector",
        )

        self.assertEqual(result["solution_assignments"], [1, 2, 3])
        self.assertEqual(result["n_solutions"], 3)
        self.assertEqual(result["quantum_search_calls"], 1)
        self.assertEqual(empty_result["solution_assignments"], [])
        self.assertEqual(empty_result["exact_completion_queries"], 0)
        self.assertEqual(empty_result["exact_completion_evaluations"], 4)
        self.assertEqual(
            result["completion_method"],
            "single_grover_with_exhaustive_classical_completion",
        )

    def test_grover_enumerator_runs_one_search_then_checks_remaining_inputs(self):
        good = BooleanCircuit(
            ("a", "b"),
            (LogicGate("OR", ("a", "b"), "y"),),
            ("y",),
        )
        faulty = BooleanCircuit(
            ("a", "b"),
            (LogicGate("CONST0", (), "zero"),),
            ("zero",),
        )

        with patch(
            "grover.run_grover_miter",
            return_value={
                "search_status": "found",
                "detected_assignment": "10",
            },
        ) as search:
            result = enumerate_miter_solutions_quantum(good, faulty)

        self.assertEqual(result["solution_assignments"], [1, 2, 3])
        self.assertEqual(result["quantum_search_calls"], 1)
        self.assertEqual(result["grover_solutions_found"], 1)
        self.assertEqual(result["exact_completion_evaluations"], 3)
        search.assert_called_once()
        self.assertEqual(search.call_args.kwargs["simulator"], "statevector")

    def test_iterative_quantum_enumerator_handles_all_inputs_as_solutions(self):
        all_marked_good = BooleanCircuit(
            ("a", "b"),
            (LogicGate("CONST1", (), "one"),),
            ("one",),
        )
        all_marked_faulty = BooleanCircuit(
            ("a", "b"),
            (LogicGate("CONST0", (), "zero"),),
            ("zero",),
        )
        full = enumerate_miter_solutions_quantum(
            all_marked_good,
            all_marked_faulty,
            simulator="statevector",
        )

        self.assertEqual(full["solution_assignments"], [0, 1, 2, 3])

    def test_phase_oracle_can_exclude_previously_found_assignments(self):
        good = BooleanCircuit(
            ("a",),
            (LogicGate("CONST1", (), "one"),),
            ("one",),
        )
        faulty = BooleanCircuit(
            ("a",),
            (LogicGate("CONST0", (), "zero"),),
            ("zero",),
        )
        workspace_count = required_miter_ancillas(good, faulty) + 1

        for assignment, expected_phase in ((0, -1), (1, 1)):
            qc = QuantumCircuit(1 + workspace_count)
            if assignment:
                qc.x(0)
            append_miter_phase_oracle(
                qc,
                good,
                faulty,
                input_qubits=[0],
                workspace_qubits=list(range(1, 1 + workspace_count)),
                excluded_assignments=(1,),
            )

            state = Statevector.from_instruction(qc).data
            self.assertAlmostEqual(state[assignment].real, expected_phase)
            self.assertTrue(
                all(
                    abs(amplitude) < 1e-10
                    for index, amplitude in enumerate(state)
                    if index != assignment
                )
            )

    def test_boyer_search_returns_after_finite_attempt_budget(self):
        samples = iter((0, 1, 2))
        with patch(
            "miter_oracle.np.random.randint",
            side_effect=(0, 1, 1),
        ) as choose_iterations:
            result = _search_unknown_k(
                maximum_interval=2,
                sample=lambda _: next(samples),
                verify=lambda _: None,
                maximum_attempts=3,
            )

        self.assertEqual(result, (1, 2, None, 3, 2))
        self.assertEqual(choose_iterations.call_count, 3)

    def test_miter_searchers_report_aborted_when_budget_is_exhausted(self):
        good = BooleanCircuit(
            ("a",),
            (LogicGate("BUF", ("a",), "y"),),
            ("y",),
        )
        faulty = BooleanCircuit(
            ("a",),
            (LogicGate("BUF", ("a",), "y"),),
            ("y",),
        )
        aborted_search = (0, 0, None, 14, 2)

        with patch("grover._search_unknown_k", return_value=aborted_search):
            grover_result = run_grover_miter(
                good,
                faulty,
                None,
                simulator="statevector",
            )

        with patch("qw_skw._search_unknown_k", return_value=aborted_search):
            skw_result = run_skw_miter(
                good,
                faulty,
                None,
                simulator="statevector",
            )

        for result in (grover_result, skw_result):
            with self.subTest(algorithm=result["oracle"]):
                self.assertEqual(result["search_status"], "aborted")
                self.assertEqual(result["search_attempts"], 14)
                self.assertIsNone(result["detected_assignment"])
                self.assertIn("non e'", result["warning"])

    def assert_oracle_action(
        self, good, faulty, assignment, coin_value=None, coin_width=1
    ):
        n_inputs = len(good.inputs)
        n_work = required_miter_ancillas(good, faulty)
        n_coin = coin_width if coin_value is not None else 0
        qc = QuantumCircuit(n_inputs + n_work + n_coin)

        for qubit, value in enumerate(assignment):
            if value:
                qc.x(qubit)
        coin_qubits = []
        if coin_value is not None:
            coin_qubits = list(range(n_inputs + n_work, n_inputs + n_work + n_coin))
            for bit, qubit in enumerate(coin_qubits):
                if (coin_value >> bit) & 1:
                    qc.x(qubit)

        append_miter_phase_oracle(
            qc,
            good,
            faulty,
            input_qubits=list(range(n_inputs)),
            workspace_qubits=list(range(n_inputs, n_inputs + n_work)),
            coin_zero_controls=coin_qubits,
        )

        state = Statevector.from_instruction(qc).data
        input_index = sum(value << qubit for qubit, value in enumerate(assignment))
        basis_index = input_index
        if coin_value is not None:
            basis_index |= coin_value << (n_inputs + n_work)

        self.assertAlmostEqual(abs(state[basis_index]), 1.0)
        self.assertTrue(
            all(
                abs(amplitude) < 1e-10
                for index, amplitude in enumerate(state)
                if index != basis_index
            )
        )
        detected = _evaluate(good, assignment) != _evaluate(faulty, assignment)
        expected_phase = -1 if detected and coin_value in (None, 0) else 1
        self.assertAlmostEqual(state[basis_index].real, expected_phase)
        self.assertAlmostEqual(state[basis_index].imag, 0.0)

    def test_supported_gate_functions_against_const_zero(self):
        two_input_ops = ("AND", "NAND", "OR", "NOR", "XOR", "XNOR")
        one_input_ops = ("BUF", "NOT")

        for op in two_input_ops:
            with self.subTest(op=op):
                good = BooleanCircuit(
                    ("a", "b"),
                    (LogicGate(op, ("a", "b"), "y"),),
                    ("y",),
                )
                faulty = BooleanCircuit(
                    ("a", "b"),
                    (LogicGate("CONST0", (), "zero"),),
                    ("zero",),
                )
                for a in (0, 1):
                    for b in (0, 1):
                        self.assert_oracle_action(good, faulty, (a, b))

        for op in one_input_ops:
            with self.subTest(op=op):
                good = BooleanCircuit(
                    ("a",),
                    (LogicGate(op, ("a",), "y"),),
                    ("y",),
                )
                faulty = BooleanCircuit(
                    ("a",),
                    (LogicGate("CONST0", (), "zero"),),
                    ("zero",),
                )
                for a in (0, 1):
                    self.assert_oracle_action(good, faulty, (a,))

        good = BooleanCircuit(
            ("a",),
            (LogicGate("CONST1", (), "one"),),
            ("one",),
        )
        faulty = BooleanCircuit(
            ("a",),
            (LogicGate("CONST0", (), "zero"),),
            ("zero",),
        )
        self.assert_oracle_action(good, faulty, (0,))

    def test_multiple_outputs_and_shared_primary_output(self):
        good = BooleanCircuit(
            ("a", "b"),
            (LogicGate("XOR", ("a", "b"), "parity"),),
            ("parity", "a"),
        )
        faulty = BooleanCircuit(
            ("a", "b"),
            (LogicGate("AND", ("a", "b"), "carry"),),
            ("carry", "b"),
        )
        for a in (0, 1):
            for b in (0, 1):
                self.assert_oracle_action(good, faulty, (a, b))

    def test_coin_zero_control_applies_skw_marking_condition(self):
        good = BooleanCircuit(
            ("a", "b"),
            (LogicGate("AND", ("a", "b"), "y"),),
            ("y",),
        )
        faulty = BooleanCircuit(
            ("a", "b"),
            (LogicGate("CONST0", (), "zero"),),
            ("zero",),
        )
        for coin_value in (0, 1):
            self.assert_oracle_action(good, faulty, (1, 1), coin_value)

    def test_multi_qubit_coin_marks_only_the_all_zero_state(self):
        good = BooleanCircuit(
            ("a", "b"),
            (LogicGate("AND", ("a", "b"), "y"),),
            ("y",),
        )
        faulty = BooleanCircuit(
            ("a", "b"),
            (LogicGate("CONST0", (), "zero"),),
            ("zero",),
        )
        for coin_value in range(4):
            self.assert_oracle_action(
                good, faulty, (1, 1), coin_value, coin_width=2
            )

    def test_grover_and_skw_runners_use_the_miter_oracle(self):
        good = BooleanCircuit(
            ("a", "b"),
            (LogicGate("AND", ("a", "b"), "y"),),
            ("y",),
        )
        faulty = BooleanCircuit(
            ("a", "b"),
            (LogicGate("CONST0", (), "zero"),),
            ("zero",),
        )
        equivalent_cnf = "p cnf 2 2\n1 0\n2 0\n"

        results = (
            (
                run_grover(equivalent_cnf, simulator="statevector"),
                run_grover_miter(good, faulty, [3], simulator="statevector"),
            ),
            (
                run_skw(equivalent_cnf, simulator="statevector"),
                run_skw_miter(good, faulty, [3], simulator="statevector"),
            ),
        )

        for cnf_result, miter_result in results:
            with self.subTest(algorithm=miter_result["oracle"]):
                self.assertEqual(miter_result["solution_assignments"], ["11"])
                self.assertEqual(miter_result["best_assignment"], "11")
                self.assertEqual(len(cnf_result["history"]), len(miter_result["history"]))
                for cnf_probability, miter_probability in zip(
                    cnf_result["history"], miter_result["history"]
                ):
                    self.assertAlmostEqual(cnf_probability, miter_probability)

    def test_grover_uses_boyer_increasing_iteration_intervals(self):
        good = BooleanCircuit(
            ("a", "b", "c"),
            (LogicGate("AND", ("a", "b", "c"), "y"),),
            ("y",),
        )
        faulty = BooleanCircuit(
            ("a", "b", "c"),
            (LogicGate("CONST0", (), "zero"),),
            ("zero",),
        )

        with (
            patch(
                "miter_oracle.np.random.randint",
                side_effect=[0, 1, 2],
            ) as choose_iterations,
            patch(
                "grover.sample_input_assignment",
                side_effect=[0, 0, 7],
            ),
        ):
            result = run_grover_miter(
                good,
                faulty,
                None,
                simulator="statevector",
            )

        self.assertEqual(
            choose_iterations.call_args_list,
            [call(1), call(2), call(3)],
        )
        self.assertEqual(result["iteration_strategy"], "boyer_increasing_intervals")
        self.assertEqual(result["iteration_interval"], [0, 2])
        self.assertEqual(result["search_attempts"], 3)
        self.assertEqual(result["sampled_iteration"], 2)
        self.assertEqual(result["best_assignment"], "111")
        self.assertTrue(result["sample_detected"])
        self.assertIsNone(result["solution_assignments"])
        self.assertIsNone(result["n_solutions"])
        self.assertIsNone(result["success_probability"])

    def test_skw_checks_sampled_position_and_neighbors(self):
        good = BooleanCircuit(
            ("a", "b"),
            (LogicGate("AND", ("a", "b"), "y"),),
            ("y",),
        )
        faulty = BooleanCircuit(
            ("a", "b"),
            (LogicGate("CONST0", (), "zero"),),
            ("zero",),
        )

        with (
            patch("miter_oracle.np.random.randint", return_value=0),
            patch("qw_skw.sample_input_assignment", return_value=1),
        ):
            result = run_skw_miter(
                good,
                faulty,
                None,
                simulator="statevector",
            )

        self.assertEqual(result["iteration_strategy"], "boyer_increasing_intervals")
        self.assertEqual(result["search_attempts"], 1)
        self.assertEqual(result["sampled_assignment"], "10")
        self.assertFalse(result["sample_detected"])
        self.assertTrue(result["neighbor_detected"])
        self.assertEqual(result["detected_assignment"], "11")
        self.assertEqual(result["best_assignment"], "11")

    def test_rejects_mismatched_primary_input_order(self):
        good = BooleanCircuit(("a", "b"), (), ("a",))
        faulty = BooleanCircuit(("b", "a"), (), ("a",))
        with self.assertRaisesRegex(ValueError, "stesso ordine"):
            required_miter_ancillas(good, faulty)

    def test_rejects_non_topological_gate_list(self):
        with self.assertRaisesRegex(ValueError, "non ancora definiti"):
            BooleanCircuit(
                ("a",),
                (LogicGate("BUF", ("later",), "early"),
                 LogicGate("BUF", ("a",), "later")),
                ("early",),
            )


if __name__ == "__main__":
    unittest.main()
