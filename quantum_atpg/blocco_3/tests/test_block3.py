from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np


BLOCK_3_DIR = Path(__file__).resolve().parents[1]
BLOCK_1_DIR = BLOCK_3_DIR.parent / "blocco_1"
BLOCK_2_DIR = BLOCK_3_DIR.parent / "blocco_2"
for import_dir in (BLOCK_1_DIR, BLOCK_2_DIR, BLOCK_3_DIR):
    if str(import_dir) not in sys.path:
        sys.path.insert(0, str(import_dir))

from guided_walks import (
    guided_coin_states,
    lackadaisical_coin_state,
    simulate_coin_walk,
    static_scoap_coin,
)
from miter_oracle import (
    BooleanCircuit,
    LogicGate,
    evaluate_miter_output_mismatches,
)
from run_pipeline3 import (
    FaultExport,
    _base_fault_report,
    _load_one_fault,
    get_arguments,
    load_fault_exports,
)
from walksat_baseline import miter_to_cnf, run_miter_walksat


class GuidedWalkTests(unittest.TestCase):
    def setUp(self):
        self.good = BooleanCircuit(
            ("a", "b"),
            (LogicGate("BUF", ("a",), "y"),),
            ("y",),
        )
        self.faulty = BooleanCircuit(
            ("a", "b"),
            (LogicGate("CONST0", (), "zero"),),
            ("zero",),
        )

    def test_fault_loader_never_requests_rust_solution_enumeration(self):
        benchmark = Path("c17.bench")
        miter = SimpleNamespace(total_faults=1)

        with patch(
            "run_pipeline3.load_miter_from_atpg_rust",
            return_value=miter,
        ) as load_miter:
            loaded, _ = _load_one_fault(benchmark, 0)

        self.assertIs(loaded, miter)
        load_miter.assert_called_once_with(
            benchmark,
            fault_index=0,
            enumerate_solutions=False,
        )

    def test_fault_exports_attach_quantum_solution_assignments(self):
        miter = SimpleNamespace(
            good=self.good,
            faulty=self.faulty,
            total_faults=1,
        )
        quantum_result = {
            "solution_assignments": [1],
            "n_solutions": 1,
            "quantum_search_calls": 1,
            "grover_solutions_found": 1,
            "exact_completion_queries": 0,
            "exact_completion_evaluations": 1,
            "completion_method": (
                "single_grover_with_exhaustive_classical_completion"
            ),
        }

        with (
            patch(
                "run_pipeline3.load_miter_from_atpg_rust",
                return_value=miter,
            ) as load_miter,
            patch(
                "run_pipeline3.enumerate_miter_solutions_quantum",
                return_value=quantum_result,
            ),
        ):
            _, exports = load_fault_exports(Path("c17.bench"), 1)

        load_miter.assert_called_once_with(
            Path("c17.bench"),
            fault_index=0,
            enumerate_solutions=False,
        )
        self.assertEqual(exports[0].solution_assignments, (1,))
        self.assertEqual(
            exports[0].quantum_enumeration["quantum_search_calls"],
            1,
        )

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
        export = FaultExport(
            1,
            miter,
            0.0,
            "exported",
            solution_assignments=(),
            quantum_enumeration={},
            quantum_enumeration_seconds=0.0,
        )

        report = _base_fault_report(export, 2, 4, 2, 0.2, 0)

        self.assertEqual(report["status"], "analyzed")
        self.assertEqual(report["detectability"], "undetectable")
        self.assertEqual(report["solution_count"], 0)
        self.assertEqual(report["test_cubes"], [])

    def test_miter_exposes_each_output_mismatch(self):
        self.assertEqual(
            evaluate_miter_output_mismatches(
                self.good,
                self.faulty,
                0b01,
            ),
            (True,),
        )
        self.assertEqual(
            evaluate_miter_output_mismatches(
                self.good,
                self.faulty,
                0b10,
            ),
            (False,),
        )

    def test_lackadaisical_coin_has_requested_loop_weight(self):
        coin = lackadaisical_coin_state(2, loop_weight=3)

        self.assertAlmostEqual(float(np.vdot(coin, coin).real), 1.0)
        self.assertAlmostEqual(float(coin[-1] ** 2), 3 / 5)

    def test_static_scoap_coin_is_normalized_and_json_safe(self):
        coin, report = static_scoap_coin(self.good, self.faulty)

        self.assertAlmostEqual(float(np.vdot(coin, coin).real), 1.0)
        self.assertEqual([row["input"] for row in report], ["a", "b"])
        self.assertTrue(
            all(
                np.isfinite(float(value))
                for row in report
                for key, value in row.items()
                if key != "input"
            )
        )

    def test_guided_coin_prefers_neighbor_with_more_output_mismatches(self):
        coins, metadata = guided_coin_states(
            self.good,
            self.faulty,
            2,
            (0b01, 0b11),
        )

        self.assertAlmostEqual(float(coins[0, 0] ** 2), 2 / 3)
        self.assertAlmostEqual(float(coins[0, 1] ** 2), 1 / 3)
        self.assertEqual(
            metadata["guidance_signal"],
            "number_of_good_faulty_output_mismatches",
        )
        self.assertTrue(
            np.allclose(np.sum(coins**2, axis=1), 1.0)
        )

        probabilities = simulate_coin_walk(
            2,
            (0b01, 0b11),
            5,
            coins,
        )
        self.assertEqual(len(probabilities), 6)

    def test_lackadaisical_walk_returns_bounded_success_probabilities(self):
        coin = lackadaisical_coin_state(2)
        probabilities = simulate_coin_walk(
            2,
            (0,),
            8,
            coin,
            loop_direction=True,
        )

        self.assertEqual(len(probabilities), 9)
        self.assertAlmostEqual(probabilities[0], 0.25)
        self.assertTrue(
            all(0 <= probability <= 1 + 1e-10 for probability in probabilities)
        )

    def test_cli_defaults_to_all_variants_and_has_reproducible_parameters(self):
        args = get_arguments([])

        self.assertEqual(args.benchmark, "17")
        self.assertIsNone(args.variant)
        self.assertEqual(args.max_steps, 100)
        self.assertEqual(args.loop_weight, 1.0)
        self.assertEqual(args.seed, 0)

        selected = get_arguments(["17", "1", "--variant", "guided"])
        self.assertEqual(selected.variant, "guided")
        self.assertEqual(selected.fault, 1)

    def test_tseitin_cnf_projection_matches_miter_detection(self):
        self.assert_cnf_projection_matches_miter(self.good, self.faulty)

    def assert_cnf_projection_matches_miter(
        self,
        good: BooleanCircuit,
        faulty: BooleanCircuit,
    ):
        formula = miter_to_cnf(good, faulty)
        detected_assignments = set()
        n_auxiliary = formula.n_variables - len(formula.input_variables)

        for assignment in range(1 << len(formula.input_variables)):
            has_extension = False
            for auxiliary in range(1 << n_auxiliary):
                values = [False] * formula.n_variables
                for bit, variable in enumerate(formula.input_variables):
                    values[variable - 1] = bool((assignment >> bit) & 1)
                for bit in range(n_auxiliary):
                    values[len(formula.input_variables) + bit] = bool(
                        (auxiliary >> bit) & 1
                    )
                if all(
                    any(
                        values[abs(literal) - 1]
                        if literal > 0
                        else not values[abs(literal) - 1]
                        for literal in clause
                    )
                    for clause in formula.clauses
                ):
                    has_extension = True
                    break
            if has_extension:
                detected_assignments.add(assignment)

        expected = {
            assignment
            for assignment in range(1 << len(formula.input_variables))
            if any(
                evaluate_miter_output_mismatches(
                    good,
                    faulty,
                    assignment,
                )
            )
        }
        self.assertEqual(detected_assignments, expected)

    def test_tseitin_cnf_encodes_xor_xnor_and_multilevel_gates(self):
        for operation in ("AND", "NAND", "OR", "NOR", "XOR", "XNOR"):
            with self.subTest(operation=operation):
                good = BooleanCircuit(
                    ("a", "b"),
                    (LogicGate(operation, ("a", "b"), "y"),),
                    ("y",),
                )
                self.assert_cnf_projection_matches_miter(
                    good,
                    self.faulty,
                )

    def test_walksat_baseline_reports_reproducible_trial_metrics(self):
        parameters = (
            self.good,
            self.faulty,
        )
        report = run_miter_walksat(
            *parameters,
            n_trials=4,
            max_flips=20,
            noise_probability=0.2,
            seed=7,
        )
        repeated = run_miter_walksat(
            *parameters,
            n_trials=4,
            max_flips=20,
            noise_probability=0.2,
            seed=7,
        )

        self.assertEqual(report["algorithm"], "WalkSAT on Tseitin-encoded miter")
        self.assertEqual(report["trials"], 4)
        self.assertEqual(len(report["trial_flips"]), 4)
        self.assertEqual(report["trial_flips"], repeated["trial_flips"])
        self.assertGreater(report["cnf_clauses"], 0)

    def test_walksat_reports_no_success_when_miter_has_no_solutions(self):
        identical = BooleanCircuit(
            ("a", "b"),
            (LogicGate("AND", ("a", "b"), "y"),),
            ("y",),
        )
        report = run_miter_walksat(
            identical,
            identical,
            n_trials=2,
            max_flips=5,
            noise_probability=0,
            seed=3,
        )

        self.assertEqual(report["success_rate"], 0.0)
        self.assertEqual(report["trial_flips"], [None, None])


if __name__ == "__main__":
    unittest.main()
