import unittest

from grover import run_grover_miter
from miter_oracle import (
    BooleanCircuit,
    LogicGate,
    evaluate_miter_assignment,
)
from quantum_counting import run_quantum_counting
from qw_skw import run_skw_miter


def _miter(good_op):
    good = BooleanCircuit(
        ("a", "b"),
        (LogicGate(good_op, ("a", "b"), "y"),),
        ("y",),
    )
    faulty = BooleanCircuit(
        ("a", "b"),
        (LogicGate("CONST0", (), "zero"),),
        ("zero",),
    )
    return good, faulty


def _run_grover(good, faulty):
    return run_grover_miter(
        good,
        faulty,
        None,
        simulator="statevector",
        exact_search=True,
    )


def _assignment(result):
    text = result["detected_assignment"]
    return sum(int(bit) << index for index, bit in enumerate(text))


class ExactSearchTests(unittest.TestCase):
    def test_quantum_counting_estimates_one_solution_without_enumeration(self):
        good, faulty = _miter("AND")

        result = run_quantum_counting(good, faulty)

        self.assertEqual(result["status"], "estimated")
        self.assertEqual(result["estimated_solutions"], 1)
        self.assertGreater(result["confidence_lower_bound"], 0.9)
        self.assertGreater(result["oracle_queries"], 0)

    def test_grover_exact_finds_and_verifies_unique_solution(self):
        good, faulty = _miter("AND")

        result = _run_grover(good, faulty)

        self.assertEqual(result["search_status"], "found")
        self.assertEqual(result["n_solutions"], 1)
        self.assertTrue(
            evaluate_miter_assignment(
                good,
                faulty,
                _assignment(result),
            )
        )
        self.assertAlmostEqual(
            result["exact_metrics"]["conditional_theoretical_success_probability"],
            1.0,
        )
        self.assertGreaterEqual(
            result["exact_metrics"]["simulated_success_probability"],
            1 - 1e-10,
        )
        self.assertGreater(
            result["exact_metrics"]["oracle_queries"],
            result["exact_metrics"]["iterations"],
        )
        self.assertGreater(
            result["exact_metrics"]["n_qubits"],
            len(good.inputs),
        )

    def test_grover_exact_handles_multiple_solutions(self):
        good, faulty = _miter("OR")

        result = _run_grover(good, faulty)

        self.assertEqual(result["search_status"], "found")
        self.assertEqual(result["n_solutions"], 3)
        self.assertTrue(
            evaluate_miter_assignment(
                good,
                faulty,
                _assignment(result),
            )
        )
        self.assertAlmostEqual(
            result["exact_metrics"]["conditional_theoretical_success_probability"],
            1.0,
        )
        self.assertGreaterEqual(
            result["exact_metrics"]["simulated_success_probability"],
            1 - 1e-10,
        )

    def test_grover_exact_phase_matches_half_of_the_search_space(self):
        good, faulty = _miter("XOR")

        result = _run_grover(good, faulty)

        self.assertEqual(result["search_status"], "found")
        self.assertEqual(result["n_solutions"], 2)
        self.assertTrue(
            evaluate_miter_assignment(
                good,
                faulty,
                _assignment(result),
            )
        )
        self.assertGreaterEqual(
            result["exact_metrics"]["simulated_success_probability"],
            1 - 1e-10,
        )

    def test_grover_exact_does_not_certify_zero_from_finite_counting(self):
        good = BooleanCircuit(
            ("a", "b"),
            (LogicGate("AND", ("a", "b"), "y"),),
            ("y",),
        )
        faulty = BooleanCircuit(
            ("a", "b"),
            (LogicGate("AND", ("a", "b"), "y"),),
            ("y",),
        )

        result = _run_grover(good, faulty)

        self.assertEqual(result["search_status"], "inconclusive")
        self.assertIsNone(
            result["exact_metrics"]["theoretical_success_probability"]
        )
        self.assertIsNone(result["detected_assignment"])

    def test_grover_exact_handles_every_assignment_marked(self):
        good = BooleanCircuit(
            ("a", "b"),
            (LogicGate("CONST1", (), "one"),),
            ("one",),
        )
        faulty = BooleanCircuit(
            ("a", "b"),
            (LogicGate("CONST0", (), "zero"),),
            ("zero",),
        )

        result = _run_grover(good, faulty)

        self.assertEqual(result["search_status"], "found")
        self.assertEqual(result["n_solutions"], 4)
        self.assertAlmostEqual(
            result["exact_metrics"]["simulated_success_probability"],
            1.0,
        )
        self.assertTrue(
            evaluate_miter_assignment(
                good,
                faulty,
                _assignment(result),
            )
        )

    def test_skw_exact_reports_unproven_for_general_miter(self):
        good, faulty = _miter("AND")

        result = run_skw_miter(
            good,
            faulty,
            None,
            simulator="statevector",
            exact_search=True,
        )

        self.assertEqual(result["search_status"], "not_proven")
        self.assertIsNone(
            result["exact_metrics"]["theoretical_success_probability"]
        )
        self.assertIsNone(
            result["exact_metrics"]["simulated_success_probability"]
        )
        self.assertIn("geometria", result["warning"])


if __name__ == "__main__":
    unittest.main()
