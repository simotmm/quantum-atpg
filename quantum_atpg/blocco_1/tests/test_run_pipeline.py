import io
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import run_pipeline


class RunPipelineTests(unittest.TestCase):
    def test_main_reports_separate_wall_clock_timings_and_comparison(self):
        miter = SimpleNamespace(
            good=SimpleNamespace(inputs=("a", "b")),
            faulty=object(),
            solution_assignments=(1,),
            fault={"wire": "N1", "stuck_at": 0},
            total_faults=1,
        )
        result = {
            "n_variables": 2,
            "n_outputs": 1,
            "solution_assignments": ["01"],
            "best_iteration": 1,
            "success_probability": 0.75,
            "best_assignment": "01",
        }
        output = io.StringIO()

        with (
            patch.object(
                run_pipeline,
                "get_arguments",
                return_value=(Path("c17.bench"), 1),
            ),
            patch.object(
                run_pipeline,
                "load_miter_from_atpg_rust",
                return_value=miter,
            ) as load_miter,
            patch.object(run_pipeline, "run_grover_miter", return_value=result),
            patch.object(run_pipeline, "run_skw_miter", return_value=result),
            patch.object(
                run_pipeline,
                "perf_counter",
                side_effect=(10.0, 13.5, 20.0, 22.25, 30.0, 35.0),
            ),
            redirect_stdout(output),
        ):
            run_pipeline.main()

        report = output.getvalue()
        load_miter.assert_called_once_with(
            Path("c17.bench"),
            fault_index=0,
            enumerate_solutions=False,
        )
        self.assertIn("Preparazione miter Rust: 3.500000 s", report)
        self.assertIn("Grover: 2.250000 s", report)
        self.assertIn("Quantum Walk SKW: 5.000000 s", report)
        self.assertIn("Grover piu' rapido di 2.22x", report)

    def test_argument_rejects_rust_solution_enumeration_flag(self):
        with (
            patch(
                "sys.argv",
                ["run_pipeline.py", "17", "1", "--enumerate-solutions"],
            ),
        ):
            with self.assertRaises(SystemExit):
                run_pipeline.get_arguments()

    def test_run_fault_certifies_undetectable_after_quantum_exact_fallback(self):
        miter = SimpleNamespace(
            good=SimpleNamespace(inputs=("a", "b")),
            faulty=object(),
            solution_assignments=None,
            fault={"wire": "N1", "stuck_at": 0},
            total_faults=1,
        )
        aborted_result = {
            "search_status": "aborted",
            "search_attempts": 10,
            "max_search_attempts": 10,
            "n_variables": 2,
            "n_outputs": 1,
            "solution_assignments": None,
            "best_iteration": None,
            "sampled_iteration": 0,
            "iteration_interval": [0, 1],
            "success_probability": None,
            "best_assignment": None,
            "sampled_assignment": "00",
            "sample_detected": False,
            "neighbor_detected": False,
            "iteration_strategy": "boyer_increasing_intervals",
        }
        output = io.StringIO()

        with (
            patch.object(
                run_pipeline,
                "run_grover_miter",
                return_value=aborted_result,
            ),
            patch.object(
                run_pipeline,
                "run_skw_miter",
                return_value=aborted_result,
            ),
            patch.object(
                run_pipeline,
                "perf_counter",
                side_effect=(1.0, 2.0, 3.0, 4.0, 5.0, 6.0),
            ),
            patch.object(
                run_pipeline,
                "search_miter_exact_quantum",
                return_value=(None, 4),
            ),
            redirect_stdout(output),
        ):
            result = run_pipeline.run_fault(
                Path("c17.bench"),
                1,
                miter=miter,
            )

        self.assertEqual(result["search_status"], "undetectable")
        self.assertEqual(result["exact_queries"], 4)
        self.assertIn(
            "undetectable (verifica quantistica esatta",
            output.getvalue(),
        )
        self.assertIn("4 assegnamenti esaminati", output.getvalue())

    def test_run_fault_reports_witness_found_by_quantum_exact_fallback(self):
        miter = SimpleNamespace(
            good=SimpleNamespace(inputs=("a", "b")),
            faulty=object(),
            solution_assignments=None,
            fault={"wire": "N1", "stuck_at": 0},
            total_faults=1,
        )
        aborted_result = {
            "search_status": "aborted",
            "search_attempts": 10,
            "max_search_attempts": 10,
            "n_variables": 2,
            "n_outputs": 1,
            "solution_assignments": None,
            "best_iteration": None,
            "sampled_iteration": 0,
            "iteration_interval": [0, 1],
            "success_probability": None,
            "best_assignment": None,
            "sampled_assignment": "00",
            "sample_detected": False,
            "neighbor_detected": False,
            "iteration_strategy": "boyer_increasing_intervals",
        }
        output = io.StringIO()

        with (
            patch.object(
                run_pipeline,
                "run_grover_miter",
                return_value=aborted_result,
            ),
            patch.object(
                run_pipeline,
                "run_skw_miter",
                return_value=aborted_result,
            ),
            patch.object(
                run_pipeline,
                "perf_counter",
                side_effect=(1.0, 2.0, 3.0, 4.0, 5.0, 6.0),
            ),
            patch.object(
                run_pipeline,
                "search_miter_exact_quantum",
                return_value=(1, 2),
            ),
            redirect_stdout(output),
        ):
            result = run_pipeline.run_fault(
                Path("c17.bench"),
                1,
                miter=miter,
            )

        self.assertEqual(result["search_status"], "found")
        self.assertEqual(result["exact_assignment"], 1)
        self.assertIn("verifica quantistica esatta: 10", output.getvalue())


if __name__ == "__main__":
    unittest.main()
