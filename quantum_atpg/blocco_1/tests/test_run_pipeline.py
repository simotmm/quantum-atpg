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
            good=object(),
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
                return_value=(Path("c17.bench"), 1, False),
            ),
            patch.object(run_pipeline, "load_miter_from_atpg_rust", return_value=miter),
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
        self.assertIn("Enumerazione classica degli assegnamenti: disattivata", report)
        self.assertIn("Preparazione miter Rust: 3.500000 s", report)
        self.assertIn("Grover: 2.250000 s", report)
        self.assertIn("Quantum Walk SKW: 5.000000 s", report)
        self.assertIn("Grover piu' rapido di 2.22x", report)

    def test_argument_enables_solution_enumeration(self):
        with (
            patch(
                "sys.argv",
                ["run_pipeline.py", "17", "1", "--enumerate-solutions"],
            ),
            patch.object(
                run_pipeline,
                "get_benchmark",
                return_value=Path("c17.bench"),
            ),
        ):
            _, _, enumerate_solutions = run_pipeline.get_arguments()

        self.assertTrue(enumerate_solutions)


if __name__ == "__main__":
    unittest.main()
