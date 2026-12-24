from __future__ import annotations

import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np


BLOCK_2_DIR = Path(__file__).resolve().parents[1]
if str(BLOCK_2_DIR) not in sys.path:
    sys.path.insert(0, str(BLOCK_2_DIR))

from skw_analysis import analyze_skw, secular_prediction, simulate_skw
from run_pipeline2 import (
    _load_fault,
    analyze_fault,
    get_arguments,
    print_summary,
)
from miter_oracle import BooleanCircuit, LogicGate
from test_cube_analysis import (
    analyze_solution_geometry,
    enumerate_test_cubes,
)


class PipelineArgumentTests(unittest.TestCase):
    def test_no_arguments_select_c17_and_reasonable_limits(self):
        args = get_arguments([])

        self.assertEqual(args.benchmark, "17")
        self.assertIsNone(args.fault)
        self.assertEqual(args.max_walk_inputs, 12)
        self.assertEqual(args.max_secular_solutions, 64)
        self.assertEqual(args.max_steps, 1000)

    def test_fault_loader_never_requests_rust_solution_enumeration(self):
        miter = SimpleNamespace(total_faults=1)
        benchmark = Path("c17.bench")

        with patch(
            "run_pipeline2.load_miter_from_atpg_rust",
            return_value=miter,
        ) as load_miter:
            loaded, _ = _load_fault(benchmark, 0)

        self.assertIs(loaded, miter)
        load_miter.assert_called_once_with(
            benchmark,
            fault_index=0,
            enumerate_solutions=False,
        )

    def test_fault_analysis_uses_quantum_solution_set(self):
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
        miter = SimpleNamespace(
            good=good,
            faulty=faulty,
            fault={"wire": "N1", "stuck_at": 0},
            solution_assignments=None,
        )
        quantum_result = {
            "solution_assignments": [1, 2, 3],
            "n_solutions": 3,
            "quantum_search_calls": 1,
            "grover_solutions_found": 1,
            "exact_completion_queries": 0,
            "exact_completion_evaluations": 3,
            "completion_method": (
                "single_grover_with_exhaustive_classical_completion"
            ),
        }

        with patch(
            "run_pipeline2.enumerate_miter_solutions_quantum",
            return_value=quantum_result,
        ):
            report = analyze_fault(1, miter, 0.0, 12, 64, 5)

        self.assertEqual(report["solution_count"], 3)
        self.assertEqual(report["detectability"], "detectable")
        self.assertEqual(
            report["solution_source"],
            "single_grover_with_exhaustive_classical_completion",
        )
        self.assertEqual(report["quantum_enumeration"]["quantum_search_calls"], 1)
        self.assertEqual(report["solution_assignments"], ["10", "01", "11"])

    def test_empty_quantum_solution_set_is_reported_as_undetectable(self):
        identical = BooleanCircuit(
            ("a", "b"),
            (LogicGate("AND", ("a", "b"), "y"),),
            ("y",),
        )
        miter = SimpleNamespace(
            good=identical,
            faulty=identical,
            fault={"wire": "N1", "stuck_at": 0},
        )
        quantum_result = {
            "solution_assignments": [],
            "n_solutions": 0,
            "quantum_search_calls": 1,
            "grover_solutions_found": 0,
            "exact_completion_queries": 0,
            "exact_completion_evaluations": 4,
            "completion_method": (
                "single_grover_with_exhaustive_classical_completion"
            ),
        }

        with patch(
            "run_pipeline2.enumerate_miter_solutions_quantum",
            return_value=quantum_result,
        ):
            report = analyze_fault(1, miter, 0.0, 12, 64, 5)

        self.assertEqual(report["status"], "analyzed")
        self.assertEqual(report["detectability"], "undetectable")
        self.assertEqual(report["solution_count"], 0)
        self.assertEqual(report["test_cubes"], [])

    def test_summary_displays_metrics_and_unobservable_faults(self):
        report = {
            "benchmark": "c17.bench",
            "total_faults": 2,
            "faults": [
                {
                    "fault_number": 1,
                    "status": "analyzed",
                    "solution_count": 3,
                    "test_cubes": [{}, {}],
                    "skw": {
                        "secular_prediction": {"status": "solved"},
                        "simulation": {
                            "best_iteration_in_window": 4,
                            "best_success_probability_in_window": 0.75,
                        },
                    },
                },
                {
                    "fault_number": 2,
                    "status": "not_observable_at_primary_outputs",
                },
            ],
        }
        output = StringIO()

        with redirect_stdout(output):
            print_summary(report, Path("report.json"))

        summary = output.getvalue()
        self.assertIn("analizzati: 1", summary)
        self.assertIn("non osservabili: 1", summary)
        self.assertIn("0.750000", summary)
        self.assertIn("not_observable_at_primary_outputs", summary)
        self.assertIn("Risultati JSON: report.json", summary)


def _explicit_skw_phases(
    n_variables: int,
    marked: set[int],
) -> np.ndarray:
    n_positions = 1 << n_variables
    grover_coin = (
        2 / n_variables * np.ones((n_variables, n_variables))
        - np.eye(n_variables)
    )
    unitary = np.zeros(
        (n_positions * n_variables, n_positions * n_variables),
        dtype=complex,
    )
    for position in range(n_positions):
        for input_direction in range(n_variables):
            basis_coin = np.zeros(n_variables)
            basis_coin[input_direction] = 1
            coin_output = (
                -basis_coin
                if position in marked
                else grover_coin @ basis_coin
            )
            column = position * n_variables + input_direction
            for output_direction, amplitude in enumerate(coin_output):
                target = position ^ (1 << output_direction)
                row = target * n_variables + output_direction
                unitary[row, column] = amplitude
    return np.angle(np.linalg.eigvals(unitary))


class TestCubeAnalysisTests(unittest.TestCase):
    def test_extracts_maximal_cube_and_dimension(self):
        cubes = enumerate_test_cubes(3, (0b011, 0b111))

        self.assertEqual(len(cubes), 1)
        self.assertEqual(cubes[0].pattern(("a", "b", "c")), "11-")
        self.assertEqual(cubes[0].dimension, 1)
        self.assertEqual(cubes[0].size, 2)

    def test_overlapping_prime_cubes_cover_the_real_solution_set(self):
        solutions = (0b000, 0b001, 0b010, 0b011, 0b100)
        cubes = enumerate_test_cubes(3, solutions)

        self.assertEqual(
            {cube.pattern(("", "", "")) for cube in cubes},
            {"00-", "--0"},
        )
        geometry = analyze_solution_geometry(3, solutions, cubes)
        self.assertEqual(geometry["solution_graph"]["undirected_edges"], 5)
        self.assertEqual(
            geometry["test_cubes"]["overlapping_cube_pairs"], 1
        )

    def test_empty_solution_set_has_no_cubes_or_adjacencies(self):
        cubes = enumerate_test_cubes(2, ())
        geometry = analyze_solution_geometry(2, (), cubes)

        self.assertEqual(cubes, [])
        self.assertEqual(geometry["solution_graph"]["vertices"], 0)
        self.assertEqual(geometry["solution_graph"]["undirected_edges"], 0)


class SKWAnalysisTests(unittest.TestCase):
    def test_walk_reports_valid_marked_probability(self):
        probabilities = simulate_skw(2, (0,), 4)

        self.assertAlmostEqual(probabilities[0], 0.25)
        self.assertTrue(all(0.0 <= value <= 1.0 + 1e-10 for value in probabilities))

    def test_secular_equation_returns_a_positive_search_phase(self):
        prediction = secular_prediction(3, (0,))

        self.assertEqual(prediction["status"], "solved")
        self.assertGreater(prediction["first_positive_phase"], 0)
        self.assertGreater(prediction["predicted_iterations"], 0)
        self.assertGreater(prediction["predicted_success_probability"], 0)

    def test_secular_root_matches_explicit_marked_walk_spectrum(self):
        for n_variables, marked in ((3, {0}), (2, {0, 1})):
            with self.subTest(n_variables=n_variables, marked=marked):
                phases = _explicit_skw_phases(n_variables, marked)
                predicted = secular_prediction(n_variables, marked)
                for root in predicted["roots"]:
                    self.assertLess(
                        min(abs(phase - root["phase"]) for phase in phases),
                        1e-8,
                    )

    def test_analysis_compares_prediction_with_walk_simulation(self):
        analysis = analyze_skw(3, (0,), max_steps=20)

        prediction = analysis["secular_prediction"]
        simulation = analysis["simulation"]
        self.assertIsNotNone(
            simulation["success_probability_at_predicted_iteration"]
        )
        self.assertGreaterEqual(
            simulation["best_success_probability_in_window"],
            simulation["success_probability_at_predicted_iteration"],
        )

    def test_empty_and_full_marked_sets_have_explicit_results(self):
        empty = analyze_skw(2, (), max_steps=20)
        full = secular_prediction(2, range(4))

        self.assertEqual(
            empty["secular_prediction"]["status"],
            "no_solutions",
        )
        self.assertEqual(
            empty["simulation"]["best_success_probability_in_window"],
            0.0,
        )
        self.assertEqual(full["status"], "all_positions_marked")
        self.assertEqual(full["predicted_success_probability"], 1.0)


if __name__ == "__main__":
    unittest.main()
