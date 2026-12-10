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

    def test_pipeline_runs_one_exact_mode_per_algorithm(self):
        miter = SimpleNamespace(
            good=SimpleNamespace(inputs=("a", "b")),
            faulty=object(),
            solution_assignments=None,
            fault={"wire": "N1", "stuck_at": 0},
            total_faults=1,
        )
        grover_result = {
            "search_status": "inconclusive",
            "n_variables": 2,
            "n_outputs": 1,
            "solution_assignments": None,
            "best_iteration": 0,
            "sampled_iteration": None,
            "iteration_interval": None,
            "success_probability": None,
            "best_assignment": None,
            "sampled_assignment": None,
            "sample_detected": False,
            "iteration_strategy": "quantum_counting_phase_matched",
            "detected_assignment": None,
            "exact_metrics": {
                "conditional_theoretical_success_probability": None,
                "simulated_success_probability": None,
                "oracle_queries": 20,
                "n_qubits": 6,
                "gate_count": 40,
                "circuit_depth": 30,
                "simulation_seconds": 0.1,
                "counting": {
                    "estimated_solutions": 0,
                    "confidence_lower_bound": 0.99,
                    "oracle_queries": 20,
                    "simulation_seconds": 0.1,
                },
            },
            "warning": "K=0 non certificato.",
        }
        skw_result = {
            "search_status": "not_proven",
            "n_variables": 2,
            "n_outputs": 1,
            "solution_assignments": None,
            "best_iteration": None,
            "sampled_iteration": None,
            "iteration_interval": None,
            "success_probability": None,
            "best_assignment": None,
            "sampled_assignment": None,
            "sample_detected": False,
            "iteration_strategy": "exactness_not_proven",
            "detected_assignment": None,
            "exact_metrics": {
                "conditional_theoretical_success_probability": None,
                "simulated_success_probability": None,
                "oracle_queries": 0,
                "n_qubits": 5,
                "gate_count": 0,
                "circuit_depth": 0,
                "simulation_seconds": 0.0,
            },
            "warning": "Esattezza non dimostrata.",
        }
        output = io.StringIO()

        with (
            patch.object(
                run_pipeline,
                "run_grover_miter",
                return_value=grover_result,
            ) as grover_runner,
            patch.object(
                run_pipeline,
                "run_skw_miter",
                return_value=skw_result,
            ) as skw_runner,
            patch.object(
                run_pipeline,
                "perf_counter",
                side_effect=(1.0, 2.0, 3.0, 4.0),
            ),
            redirect_stdout(output),
        ):
            result = run_pipeline.run_fault(
                Path("c17.bench"),
                1,
                miter=miter,
            )

        self.assertEqual(result["search_status"], "inconclusive")
        self.assertIsNone(result["exact_assignment"])
        self.assertEqual(grover_runner.call_count, 1)
        self.assertEqual(skw_runner.call_count, 1)
        self.assertTrue(grover_runner.call_args.kwargs["exact_search"])
        self.assertTrue(skw_runner.call_args.kwargs["exact_search"])
        self.assertIn("inconclusivo", output.getvalue())

    def test_pipeline_reports_grover_witness_from_single_run(self):
        miter = SimpleNamespace(
            good=SimpleNamespace(inputs=("a", "b")),
            faulty=object(),
            solution_assignments=None,
            fault={"wire": "N1", "stuck_at": 0},
            total_faults=1,
        )
        grover_result = {
            "search_status": "found",
            "n_variables": 2,
            "n_outputs": 1,
            "solution_assignments": None,
            "best_iteration": 1,
            "sampled_iteration": None,
            "iteration_interval": None,
            "success_probability": 0.99,
            "best_assignment": "10",
            "sampled_assignment": "10",
            "search_attempts": 1,
            "sample_detected": True,
            "iteration_strategy": "quantum_counting_phase_matched",
            "detected_assignment": "10",
            "exact_metrics": {
                "conditional_theoretical_success_probability": 1.0,
                "simulated_success_probability": 1.0,
                "oracle_queries": 20,
                "n_qubits": 6,
                "gate_count": 40,
                "circuit_depth": 30,
                "simulation_seconds": 0.1,
                "counting": {
                    "estimated_solutions": 1,
                    "confidence_lower_bound": 0.99,
                    "oracle_queries": 18,
                    "simulation_seconds": 0.08,
                },
            },
            "warning": "K stimato.",
        }
        skw_result = {
            "search_status": "not_proven",
            "n_variables": 2,
            "n_outputs": 1,
            "solution_assignments": None,
            "best_iteration": None,
            "sampled_iteration": None,
            "iteration_interval": None,
            "success_probability": None,
            "best_assignment": None,
            "sampled_assignment": None,
            "sample_detected": False,
            "iteration_strategy": "exactness_not_proven",
            "detected_assignment": None,
            "exact_metrics": {
                "conditional_theoretical_success_probability": None,
                "simulated_success_probability": None,
                "oracle_queries": 0,
                "n_qubits": 5,
                "gate_count": 0,
                "circuit_depth": 0,
                "simulation_seconds": 0.0,
            },
            "warning": "Esattezza non dimostrata.",
        }
        output = io.StringIO()

        with (
            patch.object(
                run_pipeline,
                "run_grover_miter",
                return_value=grover_result,
            ) as grover_runner,
            patch.object(
                run_pipeline,
                "run_skw_miter",
                return_value=skw_result,
            ) as skw_runner,
            patch.object(
                run_pipeline,
                "perf_counter",
                side_effect=(1.0, 2.0, 3.0, 4.0),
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
        self.assertEqual(grover_runner.call_count, 1)
        self.assertEqual(skw_runner.call_count, 1)
        self.assertIn("trovato e verificato da Grover", output.getvalue())


if __name__ == "__main__":
    unittest.main()
